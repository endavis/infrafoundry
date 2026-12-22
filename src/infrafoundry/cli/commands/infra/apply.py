"""Apply infrastructure changes command."""

from typing import Any

import click

from infrafoundry.core.config.host_key_scope import host_key_scope
from infrafoundry.core.connect_address import connect_addresses
from infrafoundry.core.deployment_executor import default_max_workers, unfinished_deferred
from infrafoundry.core.events.run_handler import HandlerSelectionError, RunHandler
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
    "--parallel",
    is_flag=True,
    help="Apply providers in parallel (experimental)",
)
@click.option(
    "--max-workers",
    type=click.IntRange(min=1),
    envvar="INFRAFOUNDRY_MAX_WORKERS",
    default=default_max_workers,
    show_default="CPU count",
    show_envvar=True,
    help="Maximum number of parallel workers (only used with --parallel)",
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
    "--strict",
    is_flag=True,
    help="Fail instead of skipping a transient instance that is unreachable.",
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
    help="Enforce policy checks (block on error-level violations)",
)
@click.option(
    "--run-handler",
    "run_handler",
    multiple=True,
    help=(
        "After the apply, run this on_create or on_update event handler of the --package "
        "package, whether or not anything changed (can be used multiple times). Use "
        "<event>:<name> (for example on_update:setup) when a name is declared under both. "
        "Requires --package."
    ),
)
@with_orchestrator("Apply failed")
def apply(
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
    connect_address: tuple[str, ...],
    parallel: bool,
    max_workers: int,
    lock_timeout: int,
    lock_ttl: int,
    add_only: bool,
    strict: bool,
    enforce_policies: bool,
    run_handler: tuple[str, ...],
) -> None:
    """Apply infrastructure changes."""
    if (
        sum(bool(x) for x in (package_name, resource, provider or firewall or cluster or device))
        > 1
    ):
        raise click.UsageError("--package, --resource, and --provider are mutually exclusive")

    if run_handler and not package_name:
        raise click.UsageError("--run-handler requires --package")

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
        run_handlers: list[RunHandler] = []
        if run_handler and package_name:
            try:
                run_handlers = orchestrator.resolve_run_handlers(env, package_name, run_handler)
            except HandlerSelectionError as exc:
                raise click.UsageError(f"--run-handler: {exc}") from exc

        # Without --auto-approve the heading prints first, then the plan runs and prints, and
        # only then is the question asked, so the operator sees the plan before approving
        # (#2080). The orchestrator asks it with the environment lock held, always, also
        # when nothing was planned. What was approved is what is applied, or the run stops
        # (#2083): Terraform applies its saved plan, a direct runner is planned again and
        # compared just before its provider, and an edit to the configuration stops the run.
        declined = False
        if not auto_approve:
            if package_name:
                resource_desc = f" (package: {package_name})"
            elif resource:
                resource_desc = f" (resources: {', '.join(resource)})"
            elif provider or firewall or cluster or device:
                resource_desc = f" (providers: {', '.join(provider_filter or [])})"
            else:
                resource_desc = ""
            console.warning(f"About to apply infrastructure for environment: {env}{resource_desc}")
            console.warning("This will make real changes to your infrastructure.")
            if run_handlers:
                labels = ", ".join(h.label for h in run_handlers)
                console.warning(f"After the apply, runs handler(s): {labels}")

        def approve() -> bool:
            """Ask after the plan has printed; False cancels the apply."""
            nonlocal declined
            if click.confirm("Do you want to continue?", default=False):
                return True
            declined = True
            return False

        extra: dict[str, Any] = {}
        if strict:
            extra["strict"] = True
        if run_handlers:
            extra["run_handlers"] = run_handlers
        if enforce_policies:
            extra["enforce_policies"] = True
        if not auto_approve:
            extra["approve"] = approve

        with OperationTimer() as timer, connect_addresses(overrides):
            results = orchestrator.apply(
                env,
                auto_approve=auto_approve,
                resource_filter=resource_filter,
                parallel=parallel,
                max_workers=max_workers,
                package_filter=package_name,
                lock_timeout=lock_timeout,
                lock_ttl=lock_ttl,
                add_only=add_only,
                provider_filter=provider_filter,
                **extra,
            )

    if declined:
        console.warning("Apply cancelled.")
        return
    console.success(f"Apply complete! ({timer.elapsed_str})")
    for provider_name, names in unfinished_deferred(results):
        console.warning(
            f"{provider_name}: not applied: {', '.join(names)}. "
            f"Run: foundry infra apply --env {env} -P {provider_name}"
        )
