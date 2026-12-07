"""Read the config repository's ``infrafoundry.env`` at CLI startup.

The file is the same one the ``.envrc`` loader exports through direnv. Reading it here as
well means ``foundry`` run outside a direnv shell (systemd timers, cron, CI, ``ssh host
foundry ...``) uses the same settings instead of silently falling back to defaults.

The parser follows the ``.envrc`` loader's rules: split on the first ``=``, skip lines
without ``=``, keys match ``^[A-Z_][A-Z0-9_]*$``, one leading and one trailing ``"`` are
stripped, values are literal (no expansion, no command execution) and the first duplicate
wins. python-dotenv is deliberately not used because its parser differs from the loader.

The keys are matched as written: whitespace around a key (`` KEY=1``, ``KEY =1``) makes the
line invalid, as in the loader. Lines are split on ``\\n`` only. The one intentional
difference is CRLF tolerance: the shell loader keeps a trailing ``\\r`` in the value, this
parser drops one so a file saved with Windows line endings still works.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

CONFIG_ENV_FILENAME = "infrafoundry.env"

_KEY_RE = re.compile(r"[A-Z_][A-Z0-9_]*")

#: Keys outside the ``INFRAFOUNDRY_`` prefix that the file may set.
ALLOWED_EXTRA_KEYS: frozenset[str] = frozenset({"ANSIBLE_HOST_KEY_CHECKING", "OPNSENSE_VERIFY_SSL"})


def parse_config_env(text: str) -> dict[str, str]:
    """Parse ``infrafoundry.env`` content with the ``.envrc`` loader's rules.

    Differs from the shell loader only in tolerating CRLF: one trailing ``\\r`` per line is
    dropped, where the loader would keep it in the value.

    Args:
        text: File content, read without newline translation.

    Returns:
        Mapping of key to literal value; the first occurrence of a key wins.
    """
    values: dict[str, str] = {}
    for raw in text.split("\n"):
        line = raw.removesuffix("\r")
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        if not _KEY_RE.fullmatch(key):
            continue
        value = value.removesuffix('"').removeprefix('"')
        values.setdefault(key, value)
    return values


def is_allowed_key(key: str) -> bool:
    """Return whether ``key`` may be applied from ``infrafoundry.env``."""
    return key.startswith("INFRAFOUNDRY_") or key in ALLOWED_EXTRA_KEYS


@dataclass
class ConfigEnvResult:
    """Outcome of loading a config repository's ``infrafoundry.env``."""

    path: Path
    exists: bool = False
    applied: list[str] = field(default_factory=list)
    already_set: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    file_values: dict[str, str] = field(default_factory=dict)
    error: str | None = None


def load_config_env(
    config_repo: Path,
    environ: MutableMapping[str, str] | None = None,
) -> ConfigEnvResult:
    """Apply ``<config_repo>/infrafoundry.env`` to the process environment.

    Keys already set in the environment win. Keys that are not InfraFoundry's own are
    warned about and not applied.

    Args:
        config_repo: Config repository root.
        environ: Environment to update; defaults to ``os.environ``.

    Returns:
        A ``ConfigEnvResult`` describing what was applied or skipped.
    """
    target = os.environ if environ is None else environ
    path = config_repo / CONFIG_ENV_FILENAME
    result = ConfigEnvResult(path=path)
    if not path.is_file():
        return result
    result.exists = True
    try:
        text = path.read_text(encoding="utf-8", newline="")
    except (OSError, UnicodeDecodeError) as exc:
        result.error = str(exc)
        logger.warning("Cannot read %s: %s", path, exc)
        return result

    result.file_values = parse_config_env(text)
    for key, value in result.file_values.items():
        if not is_allowed_key(key):
            result.unknown.append(key)
            logger.warning("Ignoring %s in %s: not an InfraFoundry setting", key, path)
        elif key in target:
            result.already_set.append(key)
        else:
            target[key] = value
            result.applied.append(key)
    return result
