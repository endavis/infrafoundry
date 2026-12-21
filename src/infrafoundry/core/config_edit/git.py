"""The few git operations a config edit needs: find the repo, check a file, commit it.

Git runs through ``subprocess`` with list arguments. The layer never pushes, never passes
``--no-verify`` and never echoes git output.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404  # runs git with list args
from collections.abc import Callable
from pathlib import Path
from typing import Any

from infrafoundry.core.config_edit.errors import ConfigEditError

Run = Callable[..., "subprocess.CompletedProcess[Any]"]

_TIMEOUT_SECONDS = 60
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


class ConfigRepoGit:
    """Runs the git commands of a config edit."""

    def __init__(self, run: Run = subprocess.run) -> None:
        """Initialize the helper.

        Args:
            run: ``subprocess.run`` or a stand-in.
        """
        self._run = run

    def _git(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[Any]:
        try:
            return self._run(
                ["git", "-C", str(cwd), *args],
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ConfigEditError(f"git {args[0]} timed out after {_TIMEOUT_SECONDS}s") from None
        except OSError as exc:
            raise ConfigEditError(f"could not run git: {exc.strerror or exc}") from None

    @staticmethod
    def _fail(what: str, result: subprocess.CompletedProcess[Any]) -> ConfigEditError:
        detail = (result.stderr or "").strip().splitlines()
        return ConfigEditError(
            f"git {what} failed (exit {result.returncode})" + (f": {detail[-1]}" if detail else "")
        )

    def toplevel(self, path: Path) -> Path | None:
        """Return the work tree root containing ``path``, or None outside a repository.

        Args:
            path: A file or directory.
        """
        directory = path if path.is_dir() else path.parent
        result = self._git(directory, "rev-parse", "--show-toplevel")
        if result.returncode != 0:
            return None
        return Path(str(result.stdout).strip()).resolve()

    def head(self, cwd: Path) -> str | None:
        """Return the full HEAD commit of the repository containing ``cwd``.

        Args:
            cwd: A directory inside the work tree.

        Returns:
            The 40-character commit id, or None outside a repository or without a commit.
        """
        result = self._git(cwd, "rev-parse", "HEAD")
        if result.returncode != 0:
            return None
        sha = str(result.stdout).strip()
        return sha if _FULL_SHA.fullmatch(sha) else None

    def dirty_paths(self, cwd: Path, rel: str) -> list[str]:
        """List the paths under ``rel`` with modified, staged or untracked changes.

        Untracked files count unless git ignores them, and are listed one by one rather than
        as their directory. This is the one definition of "clean" (see :meth:`is_clean`).

        Args:
            cwd: A directory inside the work tree; ``rel`` is relative to it.
            rel: The path to check.

        Returns:
            The paths relative to the repository root, in git's order; empty when clean.

        Raises:
            ConfigEditError: If git fails.
        """
        result = self._git(cwd, "status", "--porcelain", "-z", "--untracked-files=all", "--", rel)
        if result.returncode != 0:
            raise self._fail("status", result)
        entries = str(result.stdout).split("\0")
        paths: list[str] = []
        index = 0
        while index < len(entries):
            entry = entries[index]
            index += 1
            if len(entry) < 4:
                continue
            paths.append(entry[3:])
            if entry[0] in "RC" or entry[1] in "RC":
                index += 1  # a rename or copy is followed by its source path
        return paths

    def is_clean(self, top: Path, rel: str) -> bool:
        """Tell whether ``rel`` has no modified, staged or untracked (not ignored) changes.

        Args:
            top: The work tree root.
            rel: The path relative to ``top``.

        Raises:
            ConfigEditError: If git fails.
        """
        return not self.dirty_paths(top, rel)

    def commit_file(self, top: Path, rel: str, message: str, author: str | None = None) -> None:
        """Commit only ``rel``, leaving anything else staged untouched.

        Args:
            top: The work tree root.
            rel: The file path relative to ``top``.
            message: The commit message.
            author: Optional ``Name <email>`` author; the configured identity otherwise.

        Raises:
            ConfigEditError: If the commit fails (for example a hook rejects it).
        """
        args = ["commit", "--quiet", "--only", "-m", message]
        if author:
            args.append(f"--author={author}")
        result = self._git(top, *args, "--", rel)
        if result.returncode != 0:
            raise self._fail("commit", result)
