"""Run health checks and record the results."""

import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import Any

import click

from infrafoundry.core.config.models import HealthConfig
from infrafoundry.core.health.engine import HealthEngine, available_checks, lock_held
from infrafoundry.core.health.notify import (
    HealthNotifyError,
    resolve_notifiers,
    send_transitions,
)
from infrafoundry.core.health.schedule import due_checks, parse_interval
from infrafoundry.core.health.store import HealthStore, StoredResult
from infrafoundry.core.health.transitions import detect_transitions, matching_mute
from infrafoundry.core.health.unattended import age_key_problem, backend_problems
from infrafoundry.core.orchestrator import Orchestrator

from ...decorators import with_orchestrator
from ...output import output_data
from ...utils import console
from ._render import render_table, render_transitions


def _preflight_and_load_credentials(func: Callable[..., Any]) -> Callable[..., Any]:
    """Run the unattended age-key preflight and load credentials before the orchestrator exists.

    ``with_orchestrator`` builds the orchestrator, and so the ``StateManager``, which can decrypt
    the state password from SOPS. The age-key preflight has to run before that.
    """

    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        ctx = click.get_current_context()
        config_dir = (ctx.obj or {}).get("config_dir")
        env = kwargs.get("env")
        if kwargs.get("unattended") and env:
            from infrafoundry.core.credential_loader import CredentialLoader

            repo = CredentialLoader(config_dir=config_dir).config_dir
            problem = age_key_problem(
                repo / "envs" / env, os.environ, Path.home(), config_repo=repo
            )
            _fail_unattended(problem)
        if env:
            from ...main import _load_env_credentials

            _load_env_credentials(env, config_dir)
        return func(*args, **kwargs)

    return wrapper


@click.command()
@click.option("--env", "-e", required=True, help="Environment name")
@click.option(
    "--checks",
    "checks",
    default=None,
    help="Comma-separated checks to run (default: all). Available: connectivity",
)
@click.option(
    "--due-only",
    "due_only",
    is_flag=True,
    help="Run only the checks whose health.checks.<name>.interval has elapsed",
)
@click.option(
    "--unattended",
    "unattended",
    is_flag=True,
    help="Fail at once, instead of prompting, when a secret needs an interactive unlock",
)
@click.option("--json", "as_json", is_flag=True, help="Print the results as JSON")
@_preflight_and_load_credentials
@with_orchestrator("Health check failed", load_credentials=False)
def check(
    ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    checks: str | None,
    due_only: bool,
    unattended: bool,
    as_json: bool,
) -> None:
    """Run read-only health checks and record the results.

    Nothing is changed on any device. Exits 1 when a check fails; an offline
    transient device is expected and does not fail. Status changes are sent to the
    notifiers of the health: section of settings.yaml, unless a mute rule applies.
    Meant to run from a timer: --due-only honours the per-check intervals and
    --unattended never prompts.

    Examples:

        foundry health check --env prod

        foundry health check --env prod --checks connectivity --json

        foundry health check --env prod --due-only --unattended
    """
    names = [n.strip() for n in checks.split(",") if n.strip()] if checks else []
    unknown = [n for n in names if n not in available_checks()]
    if unknown:
        raise click.BadParameter(
            f"unknown check(s): {', '.join(unknown)} (available: {', '.join(available_checks())})",
            param_hint="--checks",
        )

    health_context = orchestrator.health_context(env)
    env_config = health_context.env_config
    health: HealthConfig = getattr(env_config, "health", None) or HealthConfig()
    if unattended:
        _fail_unattended("; ".join(backend_problems(env_config)) or None)
    try:
        notifiers = resolve_notifiers(env_config, health.notify)
    except HealthNotifyError as exc:
        raise click.ClickException(str(exc)) from None

    unknown_scheduled = [n for n in health.checks if n not in available_checks()]
    if unknown_scheduled:
        raise click.UsageError(
            f"health.checks names unknown check(s): {', '.join(unknown_scheduled)} "
            f"(available: {', '.join(available_checks())})"
        )

    state = orchestrator.state_manager
    store = HealthStore(state.SessionLocal)
    if due_only:
        selected = names or list(available_checks())
        intervals = {n: parse_interval(c.interval) for n, c in health.checks.items() if c.interval}
        names = due_checks(selected, intervals, store.last_run_times(env), datetime.now(UTC))
        if not names:
            if as_json:
                output_data(
                    {
                        "environment": env,
                        "run_id": None,
                        "failed": False,
                        "results": [],
                        "transitions": [],
                        "notify_errors": [],
                    },
                    "json",
                )
            else:
                console.info("No check is due.")
            return

    previous = store.last_known(env)
    engine = HealthEngine(store, lambda name: lock_held(state.locks, name))
    outcome = engine.run(health_context, names)
    now = datetime.now(UTC)
    transitions = detect_transitions(env, outcome.run_id, now, previous, outcome.results)
    local_now = now.astimezone()
    muted = {
        i for i, t in enumerate(transitions) if matching_mute(t, health.mute, local_now) is not None
    }
    notify_errors = send_transitions(
        notifiers, [t for i, t in enumerate(transitions) if i not in muted]
    )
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
                "transitions": [
                    {
                        "check": t.check_name,
                        "provider": t.provider,
                        "resource": t.resource,
                        "old_status": t.old_status,
                        "new_status": t.new_status,
                        "expected": t.expected,
                        "muted": i in muted,
                    }
                    for i, t in enumerate(transitions)
                ],
                "notify_errors": notify_errors,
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
        if transitions:
            render_transitions(transitions, muted)
        for error in notify_errors:
            console.error(f"Notification failed: {error}")
    if outcome.failed or notify_errors:
        sys.exit(1)


def _fail_unattended(problem: str | None) -> None:
    """Abort an unattended run whose secrets would need a person."""
    if problem:
        raise click.ClickException(
            f"Unattended run cannot continue: {problem}. An unattended run never prompts; "
            "see the Unattended runs section of the health checks docs."
        )
