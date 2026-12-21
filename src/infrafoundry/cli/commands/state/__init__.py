"""State management command group."""

from ..audit import audit
from .backend import _backend as backend
from .copy_db import copy_db
from .init import init
from .list import list_resources as list_cmd
from .prune import prune
from .prune_history import prune_history
from .reconcile import reconcile
from .rename_env import rename_env
from .resources import resources
from .state import state

# Add subcommands to the state group
state.add_command(audit)
state.add_command(init)
state.add_command(list_cmd, name="list")
state.add_command(resources)
state.add_command(prune)
state.add_command(prune_history)
state.add_command(reconcile)
state.add_command(rename_env)
state.add_command(copy_db)
state.add_command(backend)


__all__ = ["state"]
