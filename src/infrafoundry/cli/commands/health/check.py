"""Run health checks and record the results."""

import sys
from datetime import UTC, datetime

import click

from infrafoundry.core.health.engine import HealthEngine, available_checks, lock_held
from infrafoundry.core.health.store import HealthStore, StoredResult
from infrafoundry.core.orchestrator import Orchestrator

from ...decorators import with_orchestrator
from ...output import output_data
from ...utils import console
from ._render import render_table


@click.command()
@click.option("--env", "-e", required=True, help="Environment name")
@click.option(
    "--checks",
    "checks",
    default=None,
    help="Comma-separated checks to run (default: all). Available: connectivity",
)
@click.option("--json", "as_json", is_flag=True, help="Print the results as JSON")
@with_orchestrator("Health check failed")
def check(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    checks: str | None,
    as_json: bool,
) -> None:
    """Run read-only health checks and record the results.

    Nothing is changed on any device. Exits 1 when a check fails; an offline
    transient device is expected and does not fail.

    Examples:

        foundry health check --env prod

        foundry health check --env prod --checks connectivity --json
    """
    names = [n.strip() for n in checks.split(",") if n.strip()] if checks else []
    unknown = [n for n in names if n not in available_checks()]
    if unknown:
        raise click.BadParameter(
            f"unknown check(s): {', '.join(unknown)} (available: {', '.join(available_checks())})",
            param_hint="--checks",
        )

    state = orchestrator.state_manager
    engine = HealthEngine(
        HealthStore(state.SessionLocal),
        lambda name: lock_held(state.locks, name),
    )
    outcome = engine.run(orchestrator.health_context(env), names)
    now = datetime.now(UTC)
    rows = [
        StoredResult(
            run_id=outcome.run_id,
            environment=env,
            check_name=r.check_name,
            provider=r.provider,
            resource=r.resource,
            status=r.status.value,
            expected=r.expected,
            message=r.message,
            checked_at=now,
        )
        for r in outcome.results
    ]
    if as_json:
        output_data(
            {
                "environment": env,
                "run_id": outcome.run_id,
                "failed": outcome.failed,
                "results": [row.to_dict() for row in rows],
            },
            "json",
        )
    elif not rows:
        console.info(f"Nothing to check in {env}.")
    else:
        console.header(f"Health of {env}")
        render_table(rows)
        failures = sum(1 for r in outcome.results if r.is_failure)
        if failures:
            console.error(f"{failures} of {len(rows)} check(s) failed.")
        else:
            console.success(f"All {len(rows)} check(s) passed or are expected.")
    if outcome.failed:
        sys.exit(1)
