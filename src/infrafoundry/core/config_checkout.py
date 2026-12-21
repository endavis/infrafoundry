"""The configuration repository commit an apply records and a rollback requires (#2026).

InfraFoundry only reads the checkout (``rev-parse`` and ``status``); it never checks a commit
out. A rollback refuses to run until the operator has done so.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from infrafoundry.core.config_edit.errors import ConfigEditError
from infrafoundry.core.config_edit.git import ConfigRepoGit
from infrafoundry.core.exceptions import RollbackError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConfigCheckout:
    """What is checked out in the configuration repository.

    Attributes:
        head: The HEAD commit, or None when it cannot be read (no repository, no commit).
        dirty: Whether the environment's directory has uncommitted changes: modified or staged
            tracked files, or untracked files that git does not ignore.
        dirty_paths: Those files, relative to the repository, in git's order.
    """

    head: str | None
    dirty: bool
    dirty_paths: tuple[str, ...] = ()


def read_checkout(
    envs_dir: Path, env_name: str, git: ConfigRepoGit | None = None
) -> ConfigCheckout:
    """Read the configuration repository's HEAD and the environment's uncommitted changes.

    Args:
        envs_dir: The ``envs/`` directory (git runs from there).
        env_name: The environment whose directory is checked for changes.
        git: Git helper, for tests.

    Returns:
        The checkout; ``head`` is None when git cannot read it.
    """
    helper = git or ConfigRepoGit()
    try:
        head = helper.head(envs_dir)
        if head is None:
            return ConfigCheckout(head=None, dirty=False)
        paths = tuple(helper.dirty_paths(envs_dir, env_name))
        return ConfigCheckout(head=head, dirty=bool(paths), dirty_paths=paths)
    except (ConfigEditError, OSError) as exc:
        logger.debug("could not read the configuration checkout: %s", exc)
        return ConfigCheckout(head=None, dirty=False)


def recordable_commit(envs_dir: Path, env_name: str) -> str | None:
    """Return the commit to record for a deployment, or None when it would not describe it.

    None when there is no repository or the environment has uncommitted changes, untracked
    files git does not ignore included (the loader reads them like committed ones).
    Never raises: recording a commit must not fail an apply.

    Args:
        envs_dir: The ``envs/`` directory.
        env_name: The environment being applied.
    """
    try:
        checkout = read_checkout(envs_dir, env_name)
    except Exception:  # never fail an apply over a commit record
        logger.debug("could not determine the configuration commit", exc_info=True)
        return None
    return None if checkout.dirty else checkout.head


_LISTED_PATHS = 5


def _describe(paths: tuple[str, ...]) -> str:
    """Name the offending files, a few of them, with an "and N more" note."""
    if not paths:
        return ""
    shown = ", ".join(paths[:_LISTED_PATHS])
    more = len(paths) - _LISTED_PATHS
    return f" ({shown}{f' and {more} more' if more > 0 else ''})"


def require_checkout(
    recorded: str | None, checkout: ConfigCheckout, env_name: str, deployment_id: int
) -> None:
    """Refuse unless the configuration is at the deployment's recorded commit.

    A deployment without a recorded commit passes here; the caller warns and asks.

    Args:
        recorded: The commit recorded for the deployment, or None.
        checkout: The current checkout.
        env_name: The environment being rolled back.
        deployment_id: The deployment rolled back to.

    Raises:
        RollbackError: If the checkout is unreadable, at another commit or has uncommitted
            changes, untracked files included; the message names the full commit and
            ``git checkout <sha>``.
    """
    if recorded is None:
        return
    fix = f"Check out {recorded} in the configuration repository (git checkout {recorded})"
    if checkout.head is None:
        raise RollbackError(
            f"Cannot read the configuration repository to confirm it is at commit {recorded} "
            f"of deployment {deployment_id}. {fix}, then run the rollback again."
        )
    if checkout.head != recorded:
        raise RollbackError(
            f"The configuration repository is at {checkout.head}, but deployment "
            f"{deployment_id} was applied at {recorded}. {fix}, then run the rollback again."
        )
    if checkout.dirty:
        raise RollbackError(
            f"Environment '{env_name}' has uncommitted changes{_describe(checkout.dirty_paths)}; "
            f"deployment {deployment_id} was applied at {recorded}. Commit, move or discard them "
            f"so the configuration matches that commit (git checkout {recorded}), then run the "
            "rollback again."
        )
