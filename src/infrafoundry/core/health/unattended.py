"""Preflight for unattended health runs (#1756).

An unattended run (a timer) must never wait for a person. Two phases: the age key before any SOPS
decryption, and the secret backends once the environment has loaded.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from infrafoundry.core.config.sops import is_sops_encrypted
from infrafoundry.core.config_env import CONFIG_REPO_AGE_KEY

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig

_AGE_ENCRYPTED_MARKERS = ("age-encryption.org/v1", "-----BEGIN AGE ENCRYPTED FILE-----")


def _env_has_sops_files(env_dir: Path) -> bool:
    for path in sorted(env_dir.rglob("*.y*ml")):
        try:
            if path.is_file() and is_sops_encrypted(path.read_text(encoding="utf-8")):
                return True
        except (OSError, UnicodeDecodeError):
            continue
    return False


def _find_age_key(
    env_dir: Path, environ: Mapping[str, str], home: Path, config_repo: Path | None
) -> tuple[Path | None, bool]:
    """Return the key file in the order the code uses, and whether the key is inline."""
    env_key = env_dir / "age.key"
    if env_key.is_file():
        return env_key, False
    key_file = environ.get("SOPS_AGE_KEY_FILE")
    if key_file:
        return Path(key_file), False
    if config_repo is not None:
        repo_key = config_repo / CONFIG_REPO_AGE_KEY
        if repo_key.is_file():
            return repo_key, False
    if environ.get("SOPS_AGE_KEY"):
        return None, True
    base = environ.get("XDG_CONFIG_HOME")
    default = (Path(base) if base else home / ".config") / "sops" / "age" / "keys.txt"
    return default, False


def age_key_problem(
    env_dir: Path,
    environ: Mapping[str, str],
    home: Path,
    config_repo: Path | None = None,
) -> str | None:
    """Return why a SOPS decryption could need a person, or ``None``.

    Phase 1, run before any decryption. Nothing is checked when the environment has no
    SOPS-encrypted YAML.

    Args:
        env_dir: The environment's directory (``envs/<env>``).
        environ: The process environment.
        home: The user's home directory.
        config_repo: The config repository; its ``secrets/age.key`` is the startup default.

    Returns:
        A short description of the problem.
    """
    if not env_dir.is_dir() or not _env_has_sops_files(env_dir):
        return None
    key, inline = _find_age_key(env_dir, environ, home, config_repo)
    if inline:
        return None
    if key is None or not key.is_file():
        return "no age key was found for the SOPS-encrypted files of this environment"
    try:
        head = key.read_text(encoding="utf-8", errors="replace")[:64]
    except OSError:
        return f"the age key file {key.name} cannot be read"
    if head.startswith(_AGE_ENCRYPTED_MARKERS):
        return (
            f"the age key file {key.name} is passphrase-protected and needs an interactive unlock"
        )
    return None


def backend_problems(env_config: EnvironmentConfig) -> list[str]:
    """Return why a configured secret backend could need a person (phase 2).

    Args:
        env_config: The loaded environment, with its decrypted secrets populated.

    Returns:
        One text per problem; empty when none.
    """
    from infrafoundry.secrets.backends.bitwarden import bootstrap_credentials_problem
    from infrafoundry.secrets.environment import bitwarden_backend_config

    config = bitwarden_backend_config(env_config)
    if config is None:
        return []
    problems: list[str] = []
    if shutil.which("bw") is None:
        problems.append("the Bitwarden CLI (bw) is not on PATH")
    credentials = bootstrap_credentials_problem(config)
    if credentials is not None:
        problems.append(credentials)
    return problems
