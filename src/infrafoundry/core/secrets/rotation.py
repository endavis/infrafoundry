"""Rotate an environment's SOPS files from one age key to another.

The rotation has four phases and changes no real file until every rotated copy was checked:

1. **Plan** (``SecretsRotator.plan``): find the old key, the SOPS files of the environment, the
   ``.sops.yaml`` rules that govern them and every other file those rules govern. Refusals
   happen here, before anything is created or changed.
2. **Stage**: ``sops rotate --add-age NEW --rm-age OLD FILE`` writes the re-encrypted file to
   stdout. sops creates a new data key. The ciphertext goes to a temporary directory outside the
   repository; the staged copy is checked (recipients, and that the new key decrypts it to the
   same content while the old key no longer does).
3. **Back up** the originals, then **swap** the staged files and the edited ``.sops.yaml`` in
   with atomic replaces.
4. **Verify** the swapped files. Any failure, including ``KeyboardInterrupt``, restores every
   file and ``.sops.yaml`` byte for byte.

A decrypted value lives only in memory for the comparison and is never written to disk or
logged. The old key file is never deleted or overwritten.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess  # nosec B404  # runs sops and age-keygen with list args
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.secrets.age_key_manager import environment_age_key_file, public_keys
from infrafoundry.core.secrets.sops_rules import (
    BACKUP_DIR_NAME,
    SopsConfig,
    age_recipients,
    find_sops_configs,
    replace_recipient,
    scan_sops_files,
)

Run = Callable[..., "subprocess.CompletedProcess[Any]"]

TIMEOUT_SECONDS = 120
_KEY_ENV_VARS = (
    "SOPS_AGE_KEY",
    "SOPS_AGE_KEY_FILE",
    "SOPS_AGE_KEY_CMD",
    "SOPS_AGE_SSH_PRIVATE_KEY_FILE",
)
_TEMP_PREFIX = ".infrafoundry-rotate-"


@dataclass(frozen=True)
class PlannedFile:
    """A SOPS file the rotation re-encrypts.

    Attributes:
        path: The file.
        recipients: The age recipients it lists now.
        in_env: False for a file outside the environment directory that a touched rule governs.
    """

    path: Path
    recipients: tuple[str, ...]
    in_env: bool


@dataclass(frozen=True)
class ConfigEdit:
    """One ``.sops.yaml`` rule whose old recipient is replaced.

    Attributes:
        path: The ``.sops.yaml``.
        rule_index: Index in ``creation_rules``.
    """

    path: Path
    rule_index: int


@dataclass
class RotationPlan:
    """What a rotation would do. Holds only paths and public keys."""

    env_dir: Path
    old_key_file: Path
    old_public: str | None
    new_public: str | None
    new_key_file: Path | None
    generate: bool
    old_identities: list[str] = field(default_factory=list)
    to_rotate: list[PlannedFile] = field(default_factory=list)
    already_done: list[Path] = field(default_factory=list)
    left_behind: list[Path] = field(default_factory=list)
    config_edits: list[ConfigEdit] = field(default_factory=list)
    rules_left: list[ConfigEdit] = field(default_factory=list)
    unreadable: list[Path] = field(default_factory=list)

    @property
    def outside(self) -> list[PlannedFile]:
        """Files outside the environment that a touched rule governs."""
        return [f for f in self.to_rotate if not f.in_env]


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise SecretError(f"{name} not found. Install it from https://github.com/getsops/sops")
    return path


def _atomic_write(path: Path, data: bytes, mode: int | None) -> None:
    temp = path.with_name(_TEMP_PREFIX + path.name)
    try:
        temp.write_bytes(data)
        if mode is not None:
            os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _repo_root(env_dir: Path) -> Path:
    resolved = env_dir.resolve()
    for parent in (resolved, *resolved.parents):
        if (parent / ".git").exists():
            return parent
    return resolved.parent


class SecretsRotator:
    """Rotates the SOPS files of one environment to a new age key."""

    def __init__(
        self,
        secrets_dir: Path,
        backup_dir: Path | None = None,
        run: Run | None = None,
        key_dir: Path | None = None,
    ) -> None:
        """Initialize the rotator.

        Args:
            secrets_dir: The environment directory, ``<envs>/<env>``.
            backup_dir: Where backups go (defaults to ``secrets_dir/../.secrets_backups``).
            run: ``subprocess.run`` or a stand-in, used for sops and age-keygen.
            key_dir: Where a generated key goes (defaults to ``~/.infrafoundry/age-keys``).
        """
        self.secrets_dir = secrets_dir
        self.backup_dir = backup_dir or secrets_dir.parent / BACKUP_DIR_NAME
        self.key_dir = key_dir
        self._run: Run = run or subprocess.run
        self.current_backup: Path | None = None

    # ------------------------------------------------------------------ helpers

    def display(self, path: Path) -> str:
        """Return ``path`` relative to the environment directory, with ``/`` separators."""
        return Path(os.path.relpath(path, self.secrets_dir)).as_posix()

    def describe_rule(self, edit: ConfigEdit) -> str:
        """Return a rule as ``<path> (rule <index>)``."""
        return f"{self.display(edit.path)} (rule {edit.rule_index})"

    def _sops_env(self, key_file: Path) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k not in _KEY_ENV_VARS}
        env["SOPS_AGE_KEY_FILE"] = str(key_file)
        return env

    def _sops(self, argv: list[str], key_file: Path) -> subprocess.CompletedProcess[bytes]:
        try:
            result: subprocess.CompletedProcess[bytes] = self._run(
                argv,
                capture_output=True,
                env=self._sops_env(key_file),
                timeout=TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise SecretError(f"sops {argv[1]} timed out after {TIMEOUT_SECONDS}s") from None
        except OSError as exc:
            raise SecretError(f"sops could not run: {exc.strerror or exc}") from None
        return result

    def _sops_stdout(self, argv: list[str], key_file: Path, what: str) -> bytes:
        result = self._sops(argv, key_file)
        if result.returncode != 0:
            detail = (result.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            raise SecretError(
                f"{what} failed (exit {result.returncode})" + (f": {detail[-1]}" if detail else "")
            )
        return bytes(result.stdout or b"")

    def generate_age_key(self, key_file: Path) -> str:
        """Generate a new age key pair with ``age-keygen -o``.

        Args:
            key_file: Path where the private key is saved (mode 0600 by age-keygen).

        Returns:
            The public key, read back with ``age-keygen -y``.

        Raises:
            SecretError: If the file exists or key generation fails.
        """
        if key_file.exists():
            raise SecretError(f"Key file already exists: {key_file}")
        tool = shutil.which("age-keygen")
        if tool is None:
            raise SecretError(
                "age-keygen not found. Install with: brew install age (macOS) "
                "or see https://github.com/FiloSottile/age"
            )
        if not key_file.parent.exists():
            key_file.parent.mkdir(mode=0o700, parents=True)
        try:
            result = self._run(  # fixed age-keygen argv, no shell
                [tool, "-o", str(key_file)],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
            del result
        except subprocess.CalledProcessError as exc:
            raise SecretError(f"Failed to generate age key: {exc.stderr}") from None
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SecretError(f"Failed to generate age key: {exc}") from None
        try:
            os.chmod(key_file, 0o600)
            keys = public_keys(key_file, self._run)
        except (OSError, SecretError):
            key_file.unlink(missing_ok=True)
            raise
        return keys[0]

    def _generated_key_path(self) -> Path:
        base = self.key_dir or Path.home() / ".infrafoundry" / "age-keys"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return base / f"{self.secrets_dir.name}-{stamp}.key"

    # --------------------------------------------------------------------- plan

    def plan(
        self,
        new_key_file: Path | None = None,
        generate_new_key: bool = False,
        file_patterns: list[str] | None = None,
    ) -> RotationPlan:
        """Work out what a rotation would do, changing and creating nothing.

        Args:
            new_key_file: The new age key file.
            generate_new_key: Generate the new key at rotation time instead.
            file_patterns: Glob patterns relative to the environment directory; default all.

        Returns:
            The plan.

        Raises:
            SecretError: If the request cannot be carried out; the message names the reason.
        """
        if not generate_new_key and not new_key_file:
            raise SecretError("Must specify either new_key_file or generate_new_key=True")
        if generate_new_key and new_key_file:
            raise SecretError("Cannot specify both new_key_file and generate_new_key=True")

        old_key = environment_age_key_file(self.secrets_dir)
        if old_key is None:
            raise SecretError(
                f"No old age key found: put it at {self.secrets_dir / 'age.key'} "
                "or point SOPS_AGE_KEY_FILE at it"
            )
        old_identities = public_keys(old_key, self._run)

        new_public: str | None = None
        generated_path: Path | None = None
        if new_key_file is not None:
            if not new_key_file.is_file():
                raise SecretError(f"New key file not found: {new_key_file}")
            new_keys = public_keys(new_key_file, self._run)
            if len(new_keys) != 1:
                raise SecretError(f"{new_key_file.name} must hold exactly one age identity")
            new_public = new_keys[0]
            if new_public in old_identities:
                raise SecretError("The new key is the same as the old key")
        else:
            generated_path = self._generated_key_path()
            root = _repo_root(self.secrets_dir)
            if generated_path.resolve().is_relative_to(root):
                raise SecretError(
                    f"The generated key would land inside the configuration repository ({root});"
                    " set HOME outside it or pass --new-key-file"
                )

        scan = scan_sops_files(self.secrets_dir)
        env_files = scan.files
        if not env_files:
            unread = ", ".join(self.display(path) for path in scan.unreadable)
            raise SecretError(
                f"No encrypted files found to rotate in {self.secrets_dir}"
                + (f"; the SOPS data of these files could not be read: {unread}" if unread else "")
            )
        selected = self._select(env_files, file_patterns)
        selected_paths = {path for path, _ in selected}

        candidates = [
            ident
            for ident in old_identities
            if ident != new_public and any(ident in recips for _, recips in selected)
        ]
        done = [
            path
            for path, recips in selected
            if new_public in recips and not (set(candidates) & set(recips))
        ]
        plan = RotationPlan(
            env_dir=self.secrets_dir,
            old_key_file=old_key,
            old_public=None,
            new_public=new_public,
            new_key_file=new_key_file or generated_path,
            generate=generate_new_key,
            old_identities=old_identities,
            unreadable=scan.unreadable,
        )
        if len(done) == len(selected):
            # An interrupted run can leave the files done and .sops.yaml still on the old key.
            candidates = self._old_keys_in_rules(done, old_identities, new_public)
            if not candidates:
                plan.already_done = sorted(done)
                return plan
        if len(candidates) != 1:
            reason = (
                "none of the selected files lists a key from the old key file"
                if not candidates
                else "the selected files or their rules list several keys from the old key file"
            )
            raise SecretError(f"Cannot tell which key to replace: {reason}")
        old = candidates[0]
        plan.old_public = old

        unrelated = [
            self.display(path)
            for path, recips in selected
            if old not in recips and new_public not in recips
        ]
        if unrelated:
            raise SecretError(
                "These files list neither the old nor the new key, so nothing was changed: "
                + ", ".join(unrelated)
            )
        for path, recips in selected:
            if old in recips:
                plan.to_rotate.append(PlannedFile(path, tuple(recips), True))
            else:
                plan.already_done.append(path)
        plan.left_behind = [
            path for path, recips in env_files if path not in selected_paths and old in recips
        ]
        self._plan_configs(plan, old)
        return plan

    def _old_keys_in_rules(
        self, files: list[Path], old_identities: list[str], new_public: str | None
    ) -> list[str]:
        """Return the old keys that the rules governing ``files`` still list."""
        listed: set[str] = set()
        for path in files:
            config = SopsConfig.find_for(path)
            rule = config.rule_for(path) if config else None
            if rule is not None:
                listed.update(rule.recipients)
        return [key for key in old_identities if key != new_public and key in listed]

    def _select(
        self, env_files: list[tuple[Path, list[str]]], patterns: list[str] | None
    ) -> list[tuple[Path, list[str]]]:
        if not patterns:
            return env_files
        by_path = {path.resolve(): (path, recips) for path, recips in env_files}
        chosen: dict[Path, tuple[Path, list[str]]] = {}
        for pattern in patterns:
            try:
                matches = [m.resolve() for m in self.secrets_dir.glob(pattern)]
            except (NotImplementedError, ValueError):
                raise SecretError(
                    f"--files '{pattern}' must be relative to the environment directory"
                ) from None
            hits = [m for m in matches if m in by_path]
            if not hits:
                raise SecretError(f"--files '{pattern}' matches no SOPS file in the environment")
            for hit in hits:
                chosen[hit] = by_path[hit]
        return sorted(chosen.values(), key=lambda item: item[0])

    def _plan_configs(self, plan: RotationPlan, old: str) -> None:
        env_root = self.secrets_dir.resolve()
        edits: set[tuple[Path, int]] = set()
        governing: set[Path] = set()
        for path in [*(f.path for f in plan.to_rotate), *plan.already_done]:
            config = SopsConfig.find_for(path)
            rule = config.rule_for(path) if config else None
            if config is not None:
                governing.add(config.path.resolve())
            if config is not None and rule is not None and old in rule.recipients:
                edits.add((config.path.resolve(), rule.index))
        for config_path, index in sorted(edits):
            plan.config_edits.append(ConfigEdit(config_path, index))
            known = {f.path.resolve() for f in plan.to_rotate}
            scan = scan_sops_files(config_path.parent)
            for path in scan.unreadable:
                other = SopsConfig.find_for(path)
                rule = other.rule_for(path) if other else None
                if (
                    other is not None
                    and other.path.resolve() == config_path
                    and rule is not None
                    and rule.index == index
                    and not path.resolve().is_relative_to(env_root)
                ):
                    plan.unreadable.append(path)
            for path, recips in scan.files:
                resolved = path.resolve()
                if resolved in known or resolved.is_relative_to(env_root) or old not in recips:
                    continue
                other = SopsConfig.find_for(path)
                if other is None or other.path.resolve() != config_path:
                    continue
                rule = other.rule_for(path)
                if rule is not None and rule.index == index:
                    plan.to_rotate.append(PlannedFile(path, tuple(recips), False))
                    known.add(resolved)
        nested = {path.resolve() for path in find_sops_configs(self.secrets_dir)}
        plan.rules_left = [
            ConfigEdit(path, rule.index)
            for path in sorted(governing | nested)
            for rule in SopsConfig.load(path).rules
            if old in rule.recipients and (path, rule.index) not in edits
        ]

    # ------------------------------------------------------------------- rotate

    def rotate(
        self,
        new_key_file: Path | None = None,
        generate_new_key: bool = False,
        file_patterns: list[str] | None = None,
        verify: bool = True,
        keep_backup: bool = True,
    ) -> dict[str, Any]:
        """Rotate the environment's SOPS files to a new age key.

        Args:
            new_key_file: The new age key file (exclusive with ``generate_new_key``).
            generate_new_key: Generate the key under ``~/.infrafoundry/age-keys``.
            file_patterns: Glob patterns relative to the environment; default all SOPS files.
            verify: Run the decrypt checks (``--no-verify`` skips them; the recipient checks
                always run).
            keep_backup: Keep the backup of the originals after success.

        Returns:
            A dict with ``success``, ``files_rotated``, ``outside_files``, ``left_behind``,
            ``already_done``, ``config_files``, ``rules_left``, ``unreadable``,
            ``old_public_key``, ``new_public_key``, ``new_key_file``, ``backup_path`` and
            ``errors``.

        Raises:
            SecretError: If the request is refused or the rotation fails. Every file and
                ``.sops.yaml`` is restored first.
        """
        plan = self.plan(new_key_file, generate_new_key, file_patterns)
        result: dict[str, Any] = {
            "success": True,
            "files_rotated": [],
            "outside_files": [],
            "left_behind": [self.display(p) for p in plan.left_behind],
            "already_done": [self.display(p) for p in plan.already_done],
            "config_files": [],
            "rules_left": [self.describe_rule(r) for r in plan.rules_left],
            "unreadable": [self.display(p) for p in plan.unreadable],
            "old_public_key": plan.old_public or "",
            "new_public_key": plan.new_public or "",
            "new_key_file": "",
            "backup_path": "",
            "errors": [],
        }
        if not plan.to_rotate and not plan.config_edits:
            return result

        generated: Path | None = None
        originals: dict[Path, tuple[bytes, int]] = {}
        touched: list[Path] = []
        stage_dir: Path | None = None
        backup: Path | None = None
        try:
            if plan.generate:
                assert plan.new_key_file is not None
                generated = plan.new_key_file
                plan.new_public = self.generate_age_key(generated)
                result["new_public_key"] = plan.new_public
            assert plan.new_public is not None
            assert plan.old_public is not None
            new_key = plan.new_key_file
            assert new_key is not None
            old, new = plan.old_public, plan.new_public

            config_paths = sorted({e.path for e in plan.config_edits})
            affected = [f.path for f in plan.to_rotate] + config_paths
            for path in affected:
                originals[path] = (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
            backup = self._backup(affected)
            stage_dir = Path(tempfile.mkdtemp(prefix="infrafoundry-rotate-"))

            staged: dict[Path, bytes] = {}
            for index, planned in enumerate(plan.to_rotate):
                staged[planned.path] = self._stage(
                    plan, planned, index, stage_dir, old, new, verify
                )
            for config_path in config_paths:
                text = originals[config_path][0].decode("utf-8")
                for edit in plan.config_edits:
                    if edit.path == config_path:
                        text = replace_recipient(text, edit.rule_index, old, new)
                staged[config_path] = text.encode("utf-8")

            for path in affected:
                touched.append(path)
                _atomic_write(path, staged[path], originals[path][1])
            staged.clear()

            self._verify_swapped(plan, new_key, verify)
        except BaseException as exc:
            problems = self._cleanup_failure(touched, originals, generated, backup)
            if not isinstance(exc, Exception):
                raise
            raise SecretError(f"Secrets rotation failed: {exc} ({problems})") from exc
        finally:
            if stage_dir is not None:
                shutil.rmtree(stage_dir, ignore_errors=True)

        self.current_backup = backup
        result["files_rotated"] = [self.display(f.path) for f in plan.to_rotate if f.in_env]
        result["outside_files"] = [self.display(f.path) for f in plan.outside]
        result["config_files"] = [self.display(p) for p in config_paths]
        result["new_key_file"] = str(new_key)
        if backup is not None:
            if keep_backup:
                result["backup_path"] = str(backup)
            else:
                shutil.rmtree(backup, ignore_errors=True)
        return result

    def _backup(self, paths: list[Path]) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        target = self.backup_dir / f"backup_{stamp}"
        counter = 0
        while True:
            try:
                target.mkdir()
                break
            except FileExistsError:
                counter += 1
                target = self.backup_dir / f"backup_{stamp}-{counter}"
        os.chmod(target, 0o700)
        common = Path(os.path.commonpath([str(p.resolve().parent) for p in paths]))
        for path in paths:
            dest = target / path.resolve().relative_to(common)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
        return target

    def _stage(
        self,
        plan: RotationPlan,
        planned: PlannedFile,
        index: int,
        stage_dir: Path,
        old: str,
        new: str,
        verify: bool,
    ) -> bytes:
        new_key = plan.new_key_file
        assert new_key is not None
        label = self.display(planned.path)
        argv = [_tool("sops"), "rotate", "--rm-age", old]
        if new not in planned.recipients:
            argv += ["--add-age", new]
        argv.append(str(planned.path))
        ciphertext = self._sops_stdout(argv, plan.old_key_file, f"rotating {label}")
        if not ciphertext:
            raise SecretError(f"rotating {label} produced no output")
        staged = stage_dir / f"{index}-{planned.path.name}"
        staged.write_bytes(ciphertext)

        expected = {r for r in planned.recipients if r != old} | {new}
        found = age_recipients(staged)
        if found is None or set(found) != expected:
            raise SecretError(f"{label}: the re-encrypted file lists the wrong recipients")
        if verify:
            decrypt = [_tool("sops"), "--decrypt"]
            before = self._sops_stdout([*decrypt, str(planned.path)], plan.old_key_file, label)
            after = self._sops_stdout([*decrypt, str(staged)], new_key, f"decrypting {label}")
            if before != after:
                raise SecretError(f"{label}: the re-encrypted content differs from the original")
            del before, after
            others = set(plan.old_identities) - {old}
            if (
                not others & set(found)
                and self._sops([*decrypt, str(staged)], plan.old_key_file).returncode == 0
            ):
                raise SecretError(f"{label}: the old key can still decrypt the re-encrypted file")
        return ciphertext

    def _verify_swapped(self, plan: RotationPlan, new_key: Path, verify: bool) -> None:
        assert plan.old_public is not None and plan.new_public is not None
        old, new = plan.old_public, plan.new_public
        for edit in plan.config_edits:
            rules = {r.index: r for r in SopsConfig.load(edit.path).rules}
            rule = rules.get(edit.rule_index)
            if rule is None or new not in rule.recipients or old in rule.recipients:
                raise SecretError(f"{self.display(edit.path)} does not list the new key")
        for planned in plan.to_rotate:
            found = age_recipients(planned.path)
            if found is None or new not in found or old in found:
                raise SecretError(f"{self.display(planned.path)} was not re-encrypted")
            if verify:
                self._sops_stdout(
                    [_tool("sops"), "--decrypt", str(planned.path)],
                    new_key,
                    f"decrypting {self.display(planned.path)} with the new key",
                )

    def _restore_all(self, touched: list[Path], originals: dict[Path, tuple[bytes, int]]) -> None:
        failures: list[str] = []
        for path in touched:
            data, mode = originals[path]
            try:
                _atomic_write(path, data, mode)
            except OSError:
                failures.append(self.display(path))
        if failures:
            raise SecretError("could not restore: " + ", ".join(failures))

    def _cleanup_failure(
        self,
        touched: list[Path],
        originals: dict[Path, tuple[bytes, int]],
        generated: Path | None,
        backup: Path | None,
    ) -> str:
        """Restore everything touched; return a note about what was kept. Never raises."""
        try:
            self._restore_all(touched, originals)
        except SecretError as exc:
            kept = f"; the backup is kept at {backup}" if backup else ""
            key = f"; the generated key is kept at {generated}" if generated else ""
            return f"restore FAILED, {exc}{kept}{key}"
        if generated is not None:
            generated.unlink(missing_ok=True)
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        return "every file was restored"
