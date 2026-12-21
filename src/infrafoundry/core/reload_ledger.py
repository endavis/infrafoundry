"""Read and update the reload ledger for a runner's ``pending_reloads`` report (#2033, #2034).

Shared by the apply executor and the destroy orchestrator. Both log and swallow ledger
errors so they never mask the runner's own failure.
"""

from __future__ import annotations

import logging
from typing import Any

from infrafoundry.core.state import StateManager

logger = logging.getLogger(__name__)


def read_owed_reloads(state_manager: StateManager, env_name: str, provider_name: str) -> list[str]:
    """Read the reload keys an earlier failed run left owed.

    Args:
        state_manager: State manager holding the ledger.
        env_name: Environment name.
        provider_name: Provider instance name.

    Returns:
        The owed keys, or none when the read fails.
    """
    try:
        pending = state_manager.get_pending_reloads(env_name, provider_name)
    except Exception:
        logger.exception("Could not read pending reloads for '%s'", provider_name)
        return []
    return [str(key) for key in pending] if isinstance(pending, list) else []


def sync_reload_ledger(
    state_manager: StateManager,
    deployment_id: int,
    provider_name: str,
    before: list[str],
    after: Any,
) -> None:
    """Make the ledger match the runner's ``pending_reloads`` report.

    A runner that does not report the key (``after`` is not a list) leaves it alone.

    Args:
        state_manager: State manager holding the ledger.
        deployment_id: Deployment the ledger rows belong to.
        provider_name: Provider instance name.
        before: Keys that were owed when the run started.
        after: The runner's ``pending_reloads`` report, or ``None``.
    """
    if not isinstance(after, list):
        return
    owed_now = {str(key) for key in after}
    try:
        for key in sorted(owed_now - set(before)):
            state_manager.record_reload_pending(deployment_id, provider_name, key)
        for key in sorted(set(before) - owed_now):
            state_manager.record_reload_done(deployment_id, provider_name, key)
    except Exception:
        logger.exception("Could not record pending reloads for %s", provider_name)
