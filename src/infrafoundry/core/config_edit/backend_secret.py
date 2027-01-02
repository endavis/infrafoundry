"""Write one field of a secret-backend item (``secret://<backend>/<key>``).

The second write target of ``foundry secrets set``. Nothing is committed: the config repository
is unchanged, and the backend's own item history is the record. The value is never logged and
never part of an error message.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Protocol

import yaml

from infrafoundry.core.config.sops import is_sops_encrypted
from infrafoundry.core.config_edit.errors import ConfigEditError
from infrafoundry.core.generated_secrets import reserved_item_prefix
from infrafoundry.secrets.environment import build_secret_resolver, configured_backends
from infrafoundry.secrets.protocol import SecretBackendError, SecretNotFoundError
from infrafoundry.secrets.resolver import SecretResolutionError, parse_secret_uri

if TYPE_CHECKING:
    from infrafoundry.secrets.resolver import SecretResolver

logger = logging.getLogger(__name__)


class FieldWriter(Protocol):
    """A backend that can write one field and report whether it exists."""

    def get_secret(self, key: str) -> str:
        """Return the value of ``key``."""
        ...

    def update_field(self, key: str, value: str) -> object:
        """Set one field of an existing item."""
        ...

    def describe_field(self, key: str) -> Any:
        """Return an object with ``item_exists`` and ``field_exists`` flags."""
        ...


class FieldCreator(FieldWriter, Protocol):
    """A backend with ``supports_create``, which can also create a missing item."""

    def update_field(self, key: str, value: str, *, create: bool = False) -> bool:
        """Set one field, creating a missing item when ``create``; ``True`` if created."""
        ...

    def describe_field(self, key: str, *, create: bool = False) -> Any:
        """Like ``FieldWriter.describe_field``, refusing what a create would refuse."""
        ...


@dataclass(frozen=True)
class BackendTarget:
    """A checked ``secret://`` target: configured, writable, and whether config references it."""

    uri: str
    backend: str
    key: str
    referenced: bool
    create: bool = False


@dataclass(frozen=True)
class BackendSecretResult:
    """Outcome of a backend write or dry run. Never carries the value."""

    uri: str
    backend: str
    key: str
    dry_run: bool
    item_exists: bool | None
    field_exists: bool | None
    referenced: bool
    created: bool = False


def _contains(node: object, uri: str) -> bool:
    if isinstance(node, str):
        return node == uri
    if isinstance(node, dict):
        return any(_contains(k, uri) or _contains(v, uri) for k, v in node.items())
    if isinstance(node, list):
        return any(_contains(v, uri) for v in node)
    return False


def uri_referenced(env_dir: Path, uri: str) -> bool:
    """Tell whether a plain YAML file under ``env_dir`` holds exactly ``uri`` as a value.

    SOPS-encrypted and unparsable files are skipped.

    Args:
        env_dir: The environment directory.
        uri: The full ``secret://`` URI.
    """
    if not env_dir.is_dir():
        return False
    for path in sorted(env_dir.rglob("*")):
        if path.suffix not in (".yaml", ".yml") or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
            if is_sops_encrypted(text):
                continue
            if any(_contains(doc, uri) for doc in yaml.safe_load_all(text)):
                return True
        except yaml.YAMLError, OSError, UnicodeDecodeError:
            continue
    return False


class BackendSecretEditor:
    """Writes one field of a secret-backend item, then reads it back and compares.

    Args:
        env_dir: The environment directory (to look for references to the URI).
        env: Environment name.
        env_config: The loaded environment (decrypted secrets populated).
        backend_factory: Returns the backend instance for a name; defaults to the environment's
            secret resolver.
    """

    def __init__(
        self,
        env_dir: Path,
        env: str,
        env_config: Any,
        backend_factory: Callable[[str], object] | None = None,
    ) -> None:
        """Initialize the editor."""
        self._env_dir = env_dir
        self._env = env
        self._env_config = env_config
        self._factory = backend_factory
        self._resolver: SecretResolver | None = None

    def _backend(self, name: str) -> object:
        if self._factory is not None:
            return self._factory(name)
        if self._resolver is None:
            self._resolver = build_secret_resolver(self._env_config)
        return self._resolver.get_backend(name)

    def target(self, uri: str, *, create: bool = False) -> BackendTarget:
        """Check ``uri`` and return its target. Reads no value.

        Args:
            uri: The ``secret://<backend>/<key>`` reference.
            create: Create the item if it is missing.

        Raises:
            ConfigEditError: The URI is malformed, the backend is not configured or cannot be
                written, or ``create`` is set and it cannot create items.
        """
        try:
            backend_name, key = parse_secret_uri(uri)
        except SecretResolutionError as exc:
            raise ConfigEditError(str(exc)) from None
        configured = configured_backends(self._env_config)
        if backend_name not in configured:
            raise ConfigEditError(
                f"backend '{backend_name}' is not configured for environment '{self._env}' "
                f"(configured: {sorted(configured)})"
            )
        writer = self._writer(backend_name)
        if create and getattr(writer, "supports_create", False) is not True:
            raise ConfigEditError(f"backend '{backend_name}' cannot create items")
        return BackendTarget(
            uri=uri,
            backend=backend_name,
            key=key,
            referenced=uri_referenced(self._env_dir, uri),
            create=create,
        )

    def _writer(self, backend_name: str) -> FieldWriter:
        try:
            backend = self._backend(backend_name)
        except (SecretResolutionError, SecretBackendError) as exc:
            raise ConfigEditError(str(exc)) from None
        if getattr(backend, "supports_write", False) is not True or not callable(
            getattr(backend, "update_field", None)
        ):
            raise ConfigEditError(f"backend '{backend_name}' cannot be written")
        writer: FieldWriter = backend  # type: ignore[assignment]
        return writer

    def _reserved_prefix(self, target: BackendTarget) -> str | None:
        """Return the generated-secret store's prefix when the target's item is under it."""
        prefix = reserved_item_prefix(self._env_config, self._env, target.backend)
        item = target.key.rsplit("/", 1)[0]
        return prefix if prefix is not None and item.startswith(prefix) else None

    def _missing_item(self, target: BackendTarget, writer: FieldWriter) -> ConfigEditError:
        item = target.key.rsplit("/", 1)[0]
        message = (
            f"item '{item}' does not exist in backend '{target.backend}'; nothing would be set"
        )
        prefix = self._reserved_prefix(target)
        if prefix is not None:
            message += (
                f" (names under '{prefix}' are reserved for the generated-secret store "
                "and are never created here)"
            )
        elif getattr(writer, "supports_create", False) is True:
            message += " (pass --create to create it)"
        return ConfigEditError(message)

    def inspect(self, target: BackendTarget) -> BackendSecretResult:
        """Dry run: report whether the field exists, refusing what a write would refuse.

        Reads and writes no value.

        Raises:
            ConfigEditError: The item is missing and would not be created, or the backend would
                refuse the field or the item.
        """
        writer = self._writer(target.backend)
        create = target.create and self._reserved_prefix(target) is None
        try:
            if create:
                creator: FieldCreator = writer  # type: ignore[assignment]
                state = creator.describe_field(target.key, create=True)
            else:
                state = writer.describe_field(target.key)
        except (SecretBackendError, SecretNotFoundError) as exc:
            raise ConfigEditError(str(exc)) from None
        except NotImplementedError:
            raise ConfigEditError(f"backend '{target.backend}' cannot be written") from None
        if not state.item_exists and not create:
            raise self._missing_item(target, writer)
        return BackendSecretResult(
            uri=target.uri,
            backend=target.backend,
            key=target.key,
            dry_run=True,
            item_exists=bool(state.item_exists),
            field_exists=bool(state.field_exists),
            referenced=target.referenced,
        )

    def write(self, target: BackendTarget, value: str) -> BackendSecretResult:
        """Write ``value``, read it back and compare.

        A missing item is created when ``target.create`` is set. Nothing is deleted if the
        read-back of a created item fails.

        Raises:
            ConfigEditError: The value is empty, the item is missing and would not be created,
                the write failed, or the read-back differs.
        """
        if value == "":
            raise ConfigEditError("the secret value is empty")
        writer = self._writer(target.backend)
        created = False
        try:
            if target.create and self._reserved_prefix(target) is None:
                creator: FieldCreator = writer  # type: ignore[assignment]
                created = creator.update_field(target.key, value, create=True)
            else:
                writer.update_field(target.key, value)
        except SecretNotFoundError:
            raise self._missing_item(target, writer) from None
        except SecretBackendError as exc:
            raise ConfigEditError(str(exc)) from None
        except NotImplementedError:
            raise ConfigEditError(f"backend '{target.backend}' cannot be written") from None
        note = "the item was created, but " if created else ""
        try:
            stored = writer.get_secret(target.key)
        except (SecretBackendError, SecretNotFoundError) as exc:
            raise ConfigEditError(f"{note}{exc}") from None
        except NotImplementedError:
            raise ConfigEditError(f"backend '{target.backend}' cannot be written") from None
        if not hmac.compare_digest(stored.encode("utf-8"), value.encode("utf-8")):
            raise ConfigEditError(
                f"{note}the value read back from {target.uri} differs from the value written"
            )
        logger.info("Set %s in backend '%s'", target.uri, target.backend)
        return BackendSecretResult(
            uri=target.uri,
            backend=target.backend,
            key=target.key,
            dry_run=False,
            item_exists=True,
            field_exists=True,
            referenced=target.referenced,
            created=created,
        )

    def close(self) -> None:
        """Close the default resolver, if one was built."""
        if self._resolver is not None:
            self._resolver.close()
            self._resolver = None

    def __enter__(self) -> BackendSecretEditor:
        """Enter the context."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Close on exit."""
        self.close()
