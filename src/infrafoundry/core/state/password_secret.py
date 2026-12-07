"""Resolve the state database password from the config repository's SOPS secrets.

``INFRAFOUNDRY_STATE_PASSWORD_SECRET=<path relative to the config repo>#<dotted.key>`` names a
SOPS-encrypted file and a key inside it, for example ``secrets/state.yaml#postgres.app_password``.
A PostgreSQL URL without a password then gets that value, in memory only. Precedence: the URL's
own password, then this secret, then libpq (``~/.pgpass``).

Error messages are fixed per failure category and never carry provider text, which can quote
file contents, or the password itself.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from infrafoundry.core.exceptions import StateError

logger = logging.getLogger(__name__)

PASSWORD_SECRET_ENV = "INFRAFOUNDRY_STATE_PASSWORD_SECRET"  # nosec B105  # environment variable name, not a password
CONFIG_REPO_ENV = "INFRAFOUNDRY_CONFIG_REPO"

SecretLoader = Callable[[Path, str, str], Any]
"""Loads ``(secrets_dir, filename, dotted_key)`` and returns the value at that key."""


class StatePasswordSecretError(StateError):
    """The state database password could not be resolved from its secret."""


def _fail(reference: str, reason: str) -> StatePasswordSecretError:
    """Build an error naming the setting and reference, with a fixed reason."""
    return StatePasswordSecretError(f"{PASSWORD_SECRET_ENV}={reference!r}: {reason}")


def parse_secret_reference(reference: str) -> tuple[str, str]:
    """Split ``<file>#<dotted.key>`` and validate both parts.

    Args:
        reference: The setting's value.

    Returns:
        The relative file path (POSIX form) and the dotted key.

    Raises:
        StatePasswordSecretError: If a part is empty, the path is absolute, or it uses ``..``.
    """
    file_part, sep, key = reference.partition("#")
    file_part = file_part.strip()
    key = key.strip()
    if not sep or not file_part or not key:
        raise _fail(reference, "expected '<file relative to the config repository>#<dotted.key>'.")
    if any(not part for part in key.split(".")):
        raise _fail(reference, "the key has an empty part.")
    if (
        PurePosixPath(file_part).is_absolute()
        or PureWindowsPath(file_part).is_absolute()
        or PureWindowsPath(file_part).drive
        or ".." in PurePosixPath(file_part.replace("\\", "/")).parts
    ):
        raise _fail(reference, "the file must be a path inside the config repository.")
    return file_part, key


def _sops_loader(secrets_dir: Path, filename: str, key: str) -> Any:
    """Decrypt ``filename`` in ``secrets_dir`` with SOPS and return the value at ``key``."""
    from infrafoundry.core.secrets.secret_manager import SecretManager

    return SecretManager("state", secrets_dir=secrets_dir).get_secret(filename, key)


def _config_repo(environ: Mapping[str, str]) -> Path:
    """The config repository root: ``INFRAFOUNDRY_CONFIG_REPO``, else the current directory."""
    configured = environ.get(CONFIG_REPO_ENV)
    return Path(configured) if configured else Path.cwd()


def _read_password(reference: str, environ: Mapping[str, str], loader: SecretLoader) -> str:
    """Resolve ``reference`` to the password string."""
    file_part, key = parse_secret_reference(reference)
    root = _config_repo(environ).resolve()
    secrets_file = (root / file_part).resolve()
    if not secrets_file.is_relative_to(root):
        raise _fail(reference, "the file resolves outside the config repository.")
    if not secrets_file.is_file():
        raise _fail(reference, "the secrets file does not exist in the config repository.")

    try:
        value = loader(secrets_file.parent, secrets_file.name, key)
    except (KeyError, TypeError, IndexError):
        raise _fail(reference, "the key is not present in the decrypted file.") from None
    except Exception:  # provider text can quote secrets; report a fixed message
        raise _fail(
            reference, "the file could not be decrypted (check the SOPS and age setup)."
        ) from None

    if isinstance(value, bool) or not isinstance(value, str | int | float):
        raise _fail(reference, "the key does not hold a string or number.")
    password = str(value)
    if not password:
        raise _fail(reference, "the key holds an empty value.")
    return password


def resolve_state_url(
    connection_string: str,
    *,
    environ: Mapping[str, str] | None = None,
    loader: SecretLoader | None = None,
) -> str | URL:
    """Fill in a missing PostgreSQL password from the configured SOPS secret.

    Args:
        connection_string: The state database URL.
        environ: Environment to read the setting from (default: ``os.environ``).
        loader: Secret loader (default: SOPS via ``SecretManager``).

    Returns:
        ``connection_string`` unchanged unless the setting is set and the URL is a non-SQLite
        URL without a password; then a ``URL`` carrying the password. Its string form masks it.

    Raises:
        StatePasswordSecretError: If the secret cannot be resolved.
    """
    env = os.environ if environ is None else environ
    reference = (env.get(PASSWORD_SECRET_ENV) or "").strip()
    if not reference:
        return connection_string
    try:
        url = make_url(connection_string)
    except ArgumentError:
        return connection_string
    if url.get_backend_name() == "sqlite" or url.password:
        return connection_string
    password = _read_password(reference, env, loader or _sops_loader)
    logger.debug("Resolved the state database password from the configured SOPS secret")
    return url.set(password=password)
