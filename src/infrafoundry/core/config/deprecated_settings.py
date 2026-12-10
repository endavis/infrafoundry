"""Find deprecated top-level keys in ``envs/*/settings.yaml`` (#1895).

Used by ``config doctor``. Only the top-level keys are read, with plain ``yaml.safe_load``:
the keys of a SOPS file stay in plaintext, so nothing is decrypted. A file that cannot be read
or parsed is skipped.
"""

from __future__ import annotations

from pathlib import Path

import yaml

NOTIFICATIONS_DEPRECATION = (
    "the 'notifications' block in settings.yaml is deprecated and ignored; move webhook "
    "channels to health.notify with an events: list (see docs/configuration/notifications.md)"
)


def find_deprecated_notifications(config_root: Path) -> list[str]:
    """Return the ``envs/*/settings.yaml`` files that have a top-level ``notifications`` key.

    Args:
        config_root: The config repository root (the directory holding ``envs/``).

    Returns:
        Sorted paths relative to ``config_root``, in POSIX form.
    """
    envs_dir = config_root / "envs"
    if not envs_dir.is_dir():
        return []
    found: list[str] = []
    for path in sorted(envs_dir.glob("*/settings.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        if isinstance(data, dict) and "notifications" in data:
            found.append(path.relative_to(config_root).as_posix())
    return found
