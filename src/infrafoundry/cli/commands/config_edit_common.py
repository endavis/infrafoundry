"""Shared pieces of ``foundry config set`` and ``foundry secrets set``."""

from __future__ import annotations

import sys
from collections.abc import Callable

import click

from infrafoundry.core.config_edit import (
    BackendSecretEditor,
    ConfigEditError,
    ConfigEditor,
    ConfigEditValidationError,
    EditResult,
)
from infrafoundry.core.orchestrator import Orchestrator

from ..utils import console


def build_editor(orchestrator: Orchestrator, env: str) -> ConfigEditor:
    """Build the editor for ``env`` that validates through the orchestrator.

    Args:
        orchestrator: The orchestrator of the run.
        env: Environment name.
    """
    return ConfigEditor(
        orchestrator.config_manager.base_dir / env,
        env,
        validate=lambda: orchestrator.validate_offline_errors(env),
    )


def build_backend_editor(orchestrator: Orchestrator, env: str) -> BackendSecretEditor:
    """Build the editor that writes one field of a secret-backend item for ``env``.

    Args:
        orchestrator: The orchestrator of the run.
        env: Environment name.
    """
    config_manager = orchestrator.config_manager
    env_config = config_manager.load_environment(env)
    return BackendSecretEditor(config_manager.base_dir / env, env, env_config)


def run_edit(edit: Callable[[], EditResult], *, show_diff: bool) -> None:
    """Run an edit and print its outcome; exit 1 when it was refused or reverted.

    Args:
        edit: Calls the editor.
        show_diff: Print the diff of a dry run (plain config only).
    """
    try:
        result = edit()
    except ConfigEditValidationError as exc:
        console.print(f"Not applied: {exc}", markup=False)
        for error in exc.errors:
            console.print(f"  - {error}", markup=False)
        sys.exit(1)
    except ConfigEditError as exc:
        raise click.ClickException(str(exc)) from None
    if result.dry_run:
        if show_diff and result.diff:
            # The diff is file content: byte for byte, no wrapping at the terminal width.
            click.echo(result.diff, nl=not result.diff.endswith("\n"))
        console.print(f"Dry run: nothing was written or committed ({result.rel}).", markup=False)
        return
    state = "committed" if result.committed else "not committed"
    console.print(f"Set {result.key_path} in {result.rel} ({state}).", markup=False)
