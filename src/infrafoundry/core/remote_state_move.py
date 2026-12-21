"""Move Terraform state addresses between state endpoints, remote ones included (#1862).

``move-package`` moves a package's resources between two environments. When either side
of a provider keeps its state in a remote backend, ``terraform state rm`` plus a file copy
is not possible, so the addresses are moved on local copies instead:

1. ``prepare``: pull both states into memory and run
   ``terraform state mv -state=<src> -state-out=<dst>`` on scratch copies. Nothing is
   written to a backend yet, so a failure here changes nothing.
2. ``commit_target`` then ``commit_source``: push the target first, so a failure never
   leaves the resources in no state at all, and the source after it. Before each push the
   state is read again and the move aborts when its serial or lineage changed. After each
   push the state is read back and compared.
3. Each commit registers an undo on the caller's rollback stack. Undoing a remote endpoint
   pushes the original document with the current lineage and a serial one higher, never
   ``-force``; a local endpoint gets its original bytes back, or its file removed.

Pulled state can hold secrets: it is never logged, scratch files live in a temporary
directory that only the current user can read, and it is removed after each step.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from infrafoundry.core.backend_keys import resolve_backend_location
from infrafoundry.core.config.backend_config import BackendConfig, BackendType
from infrafoundry.core.exceptions import ConfigurationError, TerraformError
from infrafoundry.core.runners.terraform_runner import TerraformRunner

if TYPE_CHECKING:
    from infrafoundry.core.config.config_manager import ConfigManager
    from infrafoundry.core.orchestrator import Orchestrator

logger = logging.getLogger(__name__)

STATE_FILENAME = "terraform.tfstate"
_SCAFFOLD_NAMES = ("backend.tf", ".terraform", ".terraform.lock.hcl")


class TargetBackend(Protocol):
    """Where the target environment keeps a provider's state."""

    def describe(self, env: str, provider: str) -> str | None:
        """Return the remote location label for a provider, or ``None`` for local state.

        Args:
            env: Target environment name.
            provider: Provider id.

        Returns:
            A label such as ``s3://example-tfstate/<key>``, or ``None`` when the target
            environment keeps this provider's state in a local file.
        """
        ...

    def render(self, env: str, provider: str, directory: Path) -> bool:
        """Write the provider's ``backend.tf`` into ``directory``.

        Args:
            env: Target environment name.
            provider: Provider id.
            directory: The provider's Terraform directory in the target environment.

        Returns:
            True when a backend was rendered.
        """
        ...


@dataclass(frozen=True)
class StateEndpoint:
    """One side of a state move.

    Attributes:
        env: Environment name.
        provider: Provider id.
        directory: The provider's Terraform working directory.
        remote: True when the state lives in a remote backend.
    """

    env: str
    provider: str
    directory: Path
    remote: bool

    @property
    def state_file(self) -> Path:
        """Return the local state file path of a local endpoint."""
        return self.directory / STATE_FILENAME


@dataclass
class PreparedMove:
    """A move computed on scratch copies, not yet written anywhere.

    Attributes:
        source: Source endpoint.
        target: Target endpoint.
        addresses: Addresses moved.
        source_original: State bytes read from the source; empty when there is none.
        target_original: State bytes read from the target; empty when there is none.
        source_new: Source state after the move.
        target_new: Target state after the move.
    """

    source: StateEndpoint
    target: StateEndpoint
    addresses: list[str]
    source_original: bytes
    target_original: bytes
    source_new: bytes
    target_new: bytes


_NEW_FILE_MODE = 0o600


def _write_private(path: Path, data: bytes, mode: int) -> None:
    """Write bytes to a file; a new file is created with ``mode``, an existing keeps its own.

    The file is created by ``os.open`` with the mode, so it is never briefly wider than
    ``mode`` (the umask can only narrow it). State can hold secrets.
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def _snapshot_file(path: Path) -> tuple[bytes, int] | None:
    """Return a file's bytes and permission bits, or ``None`` when it does not exist."""
    if not path.exists():
        return None
    return path.read_bytes(), stat.S_IMODE(path.stat().st_mode)


def _restore_file(path: Path, snapshot: tuple[bytes, int] | None) -> None:
    """Put a file back as ``_snapshot_file`` saw it: content and mode, or removed."""
    if snapshot is None:
        path.unlink(missing_ok=True)
        return
    content, mode = snapshot
    _write_private(path, content, mode)
    path.chmod(mode)


def _document(data: bytes) -> dict[str, Any] | None:
    """Parse a state document; ``None`` for empty input."""
    if not data.strip():
        return None
    doc = json.loads(data)
    if not isinstance(doc, dict):
        raise TerraformError("Terraform state is not a JSON object")
    return doc


def _identity(data: bytes) -> tuple[Any, Any] | None:
    """Return the (serial, lineage) of a state document, or ``None`` when empty."""
    doc = _document(data)
    if doc is None:
        return None
    return doc.get("serial"), doc.get("lineage")


def _resource_keys(data: bytes) -> set[tuple[str, str, str, str]]:
    """Return the (module, mode, type, name) of every resource in a state document."""
    doc = _document(data)
    if doc is None:
        return set()
    return {
        (
            str(r.get("module", "")),
            str(r.get("mode", "managed")),
            str(r.get("type", "")),
            str(r.get("name", "")),
        )
        for r in doc.get("resources", [])
    }


def _address_key(address: str) -> tuple[str, str, str, str]:
    """Return the resource key an address (``type.name`` or ``type.name[i]``) refers to."""
    base = address.split("[", 1)[0]
    mode = "managed"
    if base.startswith("data."):
        mode = "data"
        base = base[len("data.") :]
    parts = base.rsplit(".", 2)
    if len(parts) < 2:
        return "", mode, "", base
    return "", mode, parts[-2], parts[-1]


class RemoteStateMover:
    """Moves addresses between two state endpoints, either of which may be remote."""

    def __init__(self, runner: TerraformRunner) -> None:
        """Create a mover.

        Args:
            runner: Terraform runner used for init, pull, push and ``state mv``.
        """
        self._runner = runner

    def _init(self, endpoint: StateEndpoint) -> None:
        result = self._runner.initialize(endpoint.directory)
        if not result.get("success"):
            error = result.get("error", "terraform init failed")
            raise TerraformError(
                f"terraform init failed for provider '{endpoint.provider}' in environment "
                f"'{endpoint.env}': {error}"
            )

    def _read(self, endpoint: StateEndpoint) -> bytes:
        """Read an endpoint's state as bytes; empty when it holds none."""
        if endpoint.remote:
            self._init(endpoint)
            return self._runner.state_pull(endpoint.directory).encode("utf-8")
        if endpoint.state_file.exists():
            return endpoint.state_file.read_bytes()
        return b""

    def check_target_free(self, target: StateEndpoint, addresses: list[str]) -> None:
        """Raise when the target state already holds one of the addresses.

        Args:
            target: Endpoint the addresses go to.
            addresses: Resource addresses to move.

        Raises:
            ConfigurationError: If an address already exists in the target state.
        """
        self._refuse_existing(target, self._read(target), addresses)

    @staticmethod
    def _refuse_existing(target: StateEndpoint, state: bytes, addresses: list[str]) -> None:
        present = _resource_keys(state)
        taken = [a for a in addresses if _address_key(a) in present]
        if taken:
            raise ConfigurationError(
                f"Address '{taken[0]}' already exists in the target state of provider "
                f"'{target.provider}' in environment '{target.env}'"
                + (f" (and {len(taken) - 1} more)" if len(taken) > 1 else "")
                + ". Nothing was moved; remove it from the target state or choose another target."
            )

    def prepare(
        self, source: StateEndpoint, target: StateEndpoint, addresses: list[str]
    ) -> PreparedMove:
        """Read both states and move the addresses on scratch copies.

        Args:
            source: Endpoint the addresses leave.
            target: Endpoint the addresses go to.
            addresses: Resource addresses to move.

        Returns:
            The move, ready to commit. Nothing was written to either endpoint.

        Raises:
            TerraformError: If init, pull or ``state mv`` fails, or the result does not
                hold the moved addresses.
        """
        source_original = self._read(source)
        target_original = self._read(target)
        self._refuse_existing(target, target_original, addresses)
        with tempfile.TemporaryDirectory(prefix="infrafoundry-state-move-") as tmp:
            scratch = Path(tmp)
            source_file = scratch / "source.tfstate"
            target_file = scratch / "target.tfstate"
            source_file.write_bytes(source_original)
            if target_original.strip():
                target_file.write_bytes(target_original)
            self._runner.state_mv_files(source_file, target_file, addresses, scratch)
            source_new = source_file.read_bytes() if source_file.exists() else b""
            target_new = target_file.read_bytes() if target_file.exists() else b""

        wanted = {_address_key(a) for a in addresses}
        missing = wanted - _resource_keys(target_new)
        if missing:
            raise TerraformError(
                f"terraform state mv did not put {len(missing)} address(es) into the target "
                f"state of provider '{target.provider}' in environment '{target.env}'"
            )
        return PreparedMove(
            source,
            target,
            list(addresses),
            source_original,
            target_original,
            source_new,
            target_new,
        )

    def commit_target(
        self, prepared: PreparedMove, rollback_stack: list[Callable[[], None]]
    ) -> None:
        """Write the target state.

        Args:
            prepared: The move to commit.
            rollback_stack: Receives the undo as soon as the state is written.

        Raises:
            TerraformError: If the state changed since it was read, the push fails or the
                state read back differs from what was pushed.
        """
        self._write(
            prepared.target,
            before=prepared.target_original,
            after=prepared.target_new,
            rollback_stack=rollback_stack,
        )

    def commit_source(
        self, prepared: PreparedMove, rollback_stack: list[Callable[[], None]]
    ) -> None:
        """Write the source state.

        Args:
            prepared: The move to commit.
            rollback_stack: Receives the undo as soon as the state is written.

        Raises:
            TerraformError: If the state changed since it was read, the push fails or the
                state read back differs from what was pushed.
        """
        self._write(
            prepared.source,
            before=prepared.source_original,
            after=prepared.source_new,
            rollback_stack=rollback_stack,
        )

    def _write(
        self,
        endpoint: StateEndpoint,
        *,
        before: bytes,
        after: bytes,
        rollback_stack: list[Callable[[], None]],
    ) -> None:
        if not endpoint.remote:
            self._write_local(endpoint, before, after, rollback_stack)
            return
        current = self._runner.state_pull(endpoint.directory).encode("utf-8")
        if _identity(current) != _identity(before):
            raise TerraformError(
                f"The state of provider '{endpoint.provider}' in environment "
                f"'{endpoint.env}' changed while the move was prepared; nothing was pushed to it"
            )
        self._push(endpoint.directory, after)
        rollback_stack.append(lambda: self._restore_remote(endpoint, before, after))
        pulled = self._runner.state_pull(endpoint.directory).encode("utf-8")
        if _resource_keys(pulled) != _resource_keys(after):
            raise TerraformError(
                f"The state read back from provider '{endpoint.provider}' in environment "
                f"'{endpoint.env}' differs from the state pushed"
            )

    def _write_local(
        self,
        endpoint: StateEndpoint,
        before: bytes,
        after: bytes,
        rollback_stack: list[Callable[[], None]],
    ) -> None:
        endpoint.directory.mkdir(parents=True, exist_ok=True)
        state_file = endpoint.state_file
        backup = state_file.with_name(STATE_FILENAME + ".backup")
        prior_state = _snapshot_file(state_file)
        prior_backup = _snapshot_file(backup)

        def _undo() -> None:
            _restore_file(state_file, prior_state)
            _restore_file(backup, prior_backup)

        rollback_stack.append(_undo)
        if before:
            # What terraform does: keep the state it replaces, never more readable than it.
            backup_mode = _NEW_FILE_MODE & prior_state[1] if prior_state else _NEW_FILE_MODE
            _write_private(backup, before, backup_mode)
        _write_private(state_file, after, _NEW_FILE_MODE)

    def _push(self, directory: Path, data: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix="infrafoundry-state-push-") as tmp:
            state_file = Path(tmp) / "push.tfstate"
            state_file.write_bytes(data)
            self._runner.state_push(directory, state_file)

    def _restore_remote(self, endpoint: StateEndpoint, original: bytes, pushed: bytes) -> None:
        """Push the original document back over the pushed one, with a newer serial."""
        current = _document(self._runner.state_pull(endpoint.directory).encode("utf-8"))
        if current is None:
            raise TerraformError(
                f"Cannot roll back provider '{endpoint.provider}' in environment "
                f"'{endpoint.env}': its state is empty"
            )
        restored = _document(original)
        if restored is None:
            restored = _document(pushed) or {}
            restored["resources"] = []
            restored["outputs"] = {}
        restored["lineage"] = current.get("lineage")
        restored["serial"] = int(current.get("serial", 0)) + 1
        self._push(endpoint.directory, json.dumps(restored).encode("utf-8"))


def scaffold_snapshot(directory: Path) -> Callable[[], None]:
    """Remember what a directory holds so init and backend rendering can be undone.

    Args:
        directory: A provider's Terraform directory in the target environment.

    Returns:
        A callable that removes the backend files and init data created after the
        snapshot, and the directory itself when it was created and is empty again.
    """
    existed = directory.exists()
    present = {name for name in _SCAFFOLD_NAMES if (directory / name).exists()}

    def _undo() -> None:
        for name in _SCAFFOLD_NAMES:
            if name in present:
                continue
            path = directory / name
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        if not existed and directory.exists() and not any(directory.iterdir()):
            directory.rmdir()

    return _undo


class OrchestratorTargetBackend:
    """Resolve and render the target environment's backend through the orchestrator.

    The state location comes from the environment's backend settings and the peer set of
    providers that render a backend (ADR-0025), exactly as ``infra plan`` derives it.
    The orchestrator is built lazily, only when a move needs it.
    """

    def __init__(
        self,
        config_manager: ConfigManager,
        orchestrator_factory: Callable[[], Orchestrator],
    ) -> None:
        """Create the adapter.

        Args:
            config_manager: Reads an environment's backend settings.
            orchestrator_factory: Builds the orchestrator; called at most once.
        """
        self._config_manager = config_manager
        self._factory = orchestrator_factory
        self._orchestrator: Orchestrator | None = None

    def _orchestrator_instance(self) -> Orchestrator:
        if self._orchestrator is None:
            self._orchestrator = self._factory()
        return self._orchestrator

    def _backend(self, env: str) -> BackendConfig | None:
        try:
            backend = self._config_manager.load_environment(env).backend
        except FileNotFoundError:
            return None
        if not isinstance(backend, BackendConfig) or backend.type == BackendType.LOCAL:
            return None
        return backend

    def describe(self, env: str, provider: str) -> str | None:
        """Return the location label of a provider's remote state, or ``None`` if local.

        Args:
            env: Target environment name.
            provider: Provider id.

        Returns:
            The remote location, or ``None`` when the environment has no remote backend.
        """
        backend = self._backend(env)
        if backend is None:
            return None
        try:
            peers = frozenset(self._orchestrator_instance().backend_providers(env))
        except Exception as exc:  # label only: fall back to the provider alone
            logger.debug("Could not resolve the backend peers of '%s': %s", env, exc)
            peers = frozenset()
        location = resolve_backend_location(backend, provider, peers | {provider})
        if location.new is not None:
            return f"{backend.type.value}:{location.new}"
        return backend.type.value

    def render(self, env: str, provider: str, directory: Path) -> bool:
        """Write the provider's ``backend.tf`` into its target directory.

        Args:
            env: Target environment name.
            provider: Provider id.
            directory: Expected Terraform directory of the provider in ``env``.

        Returns:
            True when a backend was rendered.

        Raises:
            ConfigurationError: If the provider is not a backend-rendering provider of
                the environment, or renders into another directory than ``directory``.
        """
        providers = self._orchestrator_instance().backend_providers(env)
        found = providers.get(provider)
        if found is None:
            raise ConfigurationError(
                f"Provider '{provider}' has no resources in environment '{env}', so its "
                f"remote state location cannot be derived. Is the package config in place?"
            )
        if found.terraform_dir != directory:
            raise ConfigurationError(
                f"Provider '{provider}' renders into {found.terraform_dir}, not {directory}"
            )
        directory.mkdir(parents=True, exist_ok=True)
        renderer: Any = found
        return bool(renderer.render_backend())
