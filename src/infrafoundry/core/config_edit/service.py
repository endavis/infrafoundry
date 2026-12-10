"""Edit one value of a config or secrets file in an environment, validated and committed.

``ConfigEditor`` is the single write path into the config repo. Both the CLI and the planned web
service call it. The sequence is fixed:

1. Resolve the file inside ``<envs>/<env>/`` and check its kind (plain YAML or SOPS).
2. Check git: a repository and an untouched target file, unless committing is off.
3. Save the file's bytes, write the value, run offline validation.
4. On a validation or commit failure, restore the saved bytes.
5. Commit only that file. Never push.
"""

from __future__ import annotations

import difflib
import json
import os
import subprocess  # nosec B404  # passed to sops and git helpers
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from infrafoundry.core.config.sops import is_sops_encrypted
from infrafoundry.core.config_edit.errors import ConfigEditError, ConfigEditValidationError
from infrafoundry.core.config_edit.git import ConfigRepoGit
from infrafoundry.core.config_edit.yaml_edit import parse_key_path, parse_value, set_yaml_text
from infrafoundry.core.sops_edit import SopsEditError, set_value, sops_index, temp_path

Run = Callable[..., "subprocess.CompletedProcess[Any]"]

__all__ = ["ConfigEditError", "ConfigEditValidationError", "ConfigEditor", "EditResult"]


@dataclass(frozen=True)
class EditResult:
    """What an edit did.

    Attributes:
        file: The resolved file path.
        rel: The path relative to the environment directory, with ``/`` separators.
        key_path: The dotted key path.
        committed: Whether a commit was made.
        dry_run: Whether nothing was written.
        diff: Unified diff of a plain YAML edit; None for secrets.
    """

    file: Path
    rel: str
    key_path: str
    committed: bool
    dry_run: bool
    diff: str | None


def _restore(path: Path, original: bytes) -> None:
    temp = temp_path(path)
    try:
        temp.write_bytes(original)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class ConfigEditor:
    """Edits single values of one environment's files."""

    def __init__(
        self,
        env_dir: Path,
        env: str,
        validate: Callable[[], list[str]],
        git: ConfigRepoGit | None = None,
        run: Run = subprocess.run,
    ) -> None:
        """Initialize the editor.

        Args:
            env_dir: The environment directory, ``<envs>/<env>``.
            env: The environment name, used in the commit message.
            validate: Returns the offline validation errors after an edit.
            git: Git helper; a default one when omitted.
            run: ``subprocess.run`` or a stand-in, used for sops.
        """
        self._env_dir = env_dir
        self._env = env
        self._validate = validate
        self._git = git or ConfigRepoGit()
        self._run = run

    def resolve_file(self, file: str | Path) -> Path:
        """Resolve ``file`` against the environment directory and check it.

        Args:
            file: A path relative to the environment directory, or absolute inside it.

        Returns:
            The resolved path of an existing ``.yaml`` or ``.yml`` file.

        Raises:
            ConfigEditError: If the path leaves the environment directory, the file is missing
                or it is not a YAML file.
        """
        root = self._env_dir.resolve()
        candidate = Path(file)
        resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
        if not resolved.is_relative_to(root):
            raise ConfigEditError(f"'{file}' is outside the environment directory")
        if not resolved.is_file():
            raise ConfigEditError(f"'{file}' does not exist in the environment")
        if resolved.suffix not in (".yaml", ".yml"):
            raise ConfigEditError(f"'{file}' is not a YAML file")
        return resolved

    def _rel(self, path: Path) -> str:
        return path.relative_to(self._env_dir.resolve()).as_posix()

    def set_yaml_value(
        self,
        file: str | Path,
        key_path: str,
        raw_value: str,
        *,
        commit: bool = True,
        dry_run: bool = False,
    ) -> EditResult:
        """Set one value in a plain YAML file.

        Args:
            file: The file, relative to the environment directory.
            key_path: Dotted key path.
            raw_value: The value as YAML text (``3`` is an int, ``[a, b]`` a list).
            commit: Commit the file after validation.
            dry_run: Change nothing; return the diff.

        Returns:
            What happened.

        Raises:
            ConfigEditError: If the edit is refused or fails.
            ConfigEditValidationError: If validation fails; the file was restored.
        """
        path = self.resolve_file(file)
        rel = self._rel(path)
        text = path.read_bytes().decode("utf-8")
        if is_sops_encrypted(text):
            raise ConfigEditError(f"'{rel}' is encrypted; use `foundry secrets set`")
        segments = parse_key_path(key_path)
        new_text = set_yaml_text(text, segments, parse_value(raw_value))
        diff = "".join(
            difflib.unified_diff(
                text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=rel,
                tofile=rel,
            )
        )

        def write() -> None:
            path.write_text(new_text, encoding="utf-8", newline="")

        return self._apply(path, rel, key_path, write, commit, dry_run, diff)

    def set_secret_value(
        self,
        file: str | Path,
        key_path: str,
        value: str | None,
        *,
        commit: bool = True,
        dry_run: bool = False,
    ) -> EditResult:
        """Set one string value in a SOPS-encrypted file.

        Args:
            file: The file, relative to the environment directory.
            key_path: Dotted key path.
            value: The secret; always stored as a string. May be None on a dry run.
            commit: Commit the file after validation.
            dry_run: Change nothing.

        Returns:
            What happened. It never carries the value.

        Raises:
            ConfigEditError: If the edit is refused or fails.
            ConfigEditValidationError: If validation fails; the file was restored.
        """
        path = self.resolve_file(file)
        rel = self._rel(path)
        if not is_sops_encrypted(path.read_text(encoding="utf-8")):
            raise ConfigEditError(f"'{rel}' is not encrypted; use `foundry config set`")
        segments = parse_key_path(key_path)
        if not dry_run and not value:
            raise ConfigEditError("the secret value is empty")

        def write() -> None:
            try:
                set_value(
                    path,
                    sops_index(segments),
                    json.dumps(value),
                    self._run,
                    what=f"setting {key_path} in {rel}",
                )
            except SopsEditError as exc:
                raise ConfigEditError(str(exc)) from None

        return self._apply(path, rel, key_path, write, commit, dry_run, None)

    def _apply(
        self,
        path: Path,
        rel: str,
        key_path: str,
        write: Callable[[], None],
        commit: bool,
        dry_run: bool,
        diff: str | None,
    ) -> EditResult:
        top: Path | None = None
        if commit:
            top = self._git.toplevel(path)
            if top is None:
                raise ConfigEditError("the environment is not in a git repository; use --no-commit")
            if not self._git.is_clean(top, path.relative_to(top).as_posix()):
                raise ConfigEditError(
                    f"'{rel}' has uncommitted changes; commit or discard them first"
                )
        if dry_run:
            return EditResult(path, rel, key_path, False, True, diff)

        original = path.read_bytes()
        succeeded = False
        try:
            write()
            errors = self._validate()
            if errors:
                raise ConfigEditValidationError(
                    f"the edit makes environment '{self._env}' invalid; it was reverted", errors
                )
            if top is not None:
                self._git.commit_file(
                    top,
                    path.relative_to(top).as_posix(),
                    f"chore({self._env}): set {key_path} in {rel}",
                )
            succeeded = True
        finally:
            if not succeeded:
                _restore(path, original)
        return EditResult(path, rel, key_path, commit, False, diff)
