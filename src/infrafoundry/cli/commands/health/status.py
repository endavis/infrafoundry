"""Show the recorded health check results."""

import click

from infrafoundry.core.health.store import HealthStore
from infrafoundry.core.orchestrator import Orchestrator

from ...decorators import with_orchestrator
from ...output import output_data
from ...utils import console
from ._render import render_table


@click.command()
@click.option("--env", "-e", required=True, help="Environment name")
@click.option("--json", "as_json", is_flag=True, help="Print the results as JSON")
@click.option(
    "--history",
    "history",
    type=click.IntRange(min=1),
    default=None,
    help="Show the last N recorded results instead of the latest per target",
)
@with_orchestrator("Failed to show health status", load_credentials=False)
def status(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    as_json: bool,
    history: int | None,
) -> None:
    """Show the latest recorded health results (reads the state database only).

    Examples:

        foundry health status --env prod

        foundry health status --env prod --history 20 --json
    """
    store = HealthStore(orchestrator.state_manager.SessionLocal)
    rows = store.history(env, history) if history else store.latest(env)
    if as_json:
        output_data(
            {"environment": env, "results": [row.to_dict() for row in rows]},
            "json",
        )
        return
    if not rows:
        console.info(f"No health results recorded for {env}. Run: foundry health check --env {env}")
        return
    console.header(f"Health of {env}" + (f" (last {history})" if history else ""))
    render_table(rows, with_time=True)
