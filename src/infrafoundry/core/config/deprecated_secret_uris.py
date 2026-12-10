"""Find ``secret://env_secrets/`` references, the deprecated name of ``secret://sops/``.

Used by ``config doctor``. The scan reports a relative file path and a count per file, never a
value, and skips any file it cannot read, decrypt or parse.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from infrafoundry.core.config.sops import load_yaml_with_sops

DEPRECATED_SECRET_URI_PREFIX = "secret://env_secrets/"  # nosec B105  # URI scheme, not a password


def _count(node: Any) -> int:
    """Count the string values under ``node`` that start with the deprecated prefix."""
    if isinstance(node, str):
        return 1 if node.startswith(DEPRECATED_SECRET_URI_PREFIX) else 0
    if isinstance(node, dict):
        return sum(_count(v) for v in node.values())
    if isinstance(node, list | tuple):
        return sum(_count(v) for v in node)
    return 0


def find_deprecated_secret_uris(config_root: Path) -> list[tuple[str, int]]:
    """Return ``(relative path, count)`` per ``envs/`` file holding deprecated references.

    SOPS-encrypted files are decrypted through ``load_yaml_with_sops``. A file that cannot be
    read, decrypted or parsed is skipped silently. Files without references are not listed.

    Args:
        config_root: The config repository root (the directory holding ``envs/``).

    Returns:
        Sorted ``(path relative to config_root in POSIX form, count)`` pairs.
    """
    envs_dir = config_root / "envs"
    if not envs_dir.is_dir():
        return []
    found: list[tuple[str, int]] = []
    files = [p for p in envs_dir.rglob("*") if p.suffix in (".yaml", ".yml") and p.is_file()]
    for path in sorted(files):
        try:
            data: Any = load_yaml_with_sops(path)
        except Exception:  # any read, decrypt or parse failure skips the file
            data = None
        count = _count(data)
        if count:
            found.append((path.relative_to(config_root).as_posix(), count))
    return found
