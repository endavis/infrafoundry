"""``foundry config set``: change one value of a plain config file."""

from __future__ import annotations

import click

from infrafoundry.core.orchestrator import Orchestrator

from ...decorators import with_orchestrator
from ..config_edit_common import build_editor, run_edit


@click.command("set")
@click.option("--env", "-e", required=True, help="Environment name (e.g., dev, prod)")
@click.argument("file")
@click.argument("key_path")
@click.argument("value")
@click.option("--no-commit", is_flag=True, help="Change the file but do not commit it")
@click.option("--dry-run", is_flag=True, help="Show the change without writing or committing")
@with_orchestrator("Config set failed")
def set_value(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    file: str,
    key_path: str,
    value: str,
    no_commit: bool,
    dry_run: bool,
) -> None:
    """Set one value in a plain YAML file of an environment.

    FILE is relative to the environment directory. KEY_PATH is dotted (``a.b`` or
    ``items.1.name``). VALUE is parsed as YAML, so ``3`` is a number and ``[a, b]`` a list.
    Comments and key order stay as they are.

    The file is changed, the environment is validated offline, and the change is reverted if
    validation fails. Otherwise only that file is committed. Nothing is ever pushed. Encrypted
    files are refused: use ``foundry secrets set``.

    Examples:

        foundry config set --env test network/vlans.yaml vlans.0.mtu 9000

        foundry config set --env test settings.yaml defaults.enabled true --dry-run
    """
    editor = build_editor(orchestrator, env)
    run_edit(
        lambda: editor.set_yaml_value(file, key_path, value, commit=not no_commit, dry_run=dry_run),
        show_diff=True,
    )
