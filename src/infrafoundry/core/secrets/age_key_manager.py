"""Manages age key and SOPS configuration."""

import os
import shutil
import subprocess  # nosec B404  # runs age-keygen with list args
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from infrafoundry.core.exceptions import SecretError

Run = Callable[..., "subprocess.CompletedProcess[Any]"]


def check_age_key() -> None:
    """Check if age key is configured."""
    age_key_file = os.getenv("SOPS_AGE_KEY_FILE")
    if not age_key_file:
        raise ValueError(
            "SOPS_AGE_KEY_FILE not set. Generate a key with: age-keygen -o envs/{env_name}/age.key"
        )

    age_key_path = Path(age_key_file)
    if not age_key_path.exists():
        raise FileNotFoundError(f"Age key file not found: {age_key_file}")


def create_sops_config(secrets_dir: Path, age_public_key: str) -> None:
    """Create .sops.yaml configuration file.

    Args:
        secrets_dir: Directory to create the .sops.yaml file in.
        age_public_key: Age public key for encryption.
    """
    sops_config = {
        "creation_rules": [
            {
                "path_regex": r".*\.yaml$",
                "age": age_public_key,
            }
        ]
    }

    config_file = secrets_dir / ".sops.yaml"
    with open(config_file, "w", encoding="utf-8") as f:
        yaml.dump(sops_config, f)


def environment_age_key_file(env_dir: Path) -> Path | None:
    """Return the age key file an environment decrypts with.

    The order is the one ``CredentialLoader`` uses: ``<env_dir>/age.key`` first, then the file
    ``SOPS_AGE_KEY_FILE`` names.

    Args:
        env_dir: The environment directory, ``<envs>/<env>``.

    Returns:
        The key file, or None when neither exists.
    """
    env_key = env_dir / "age.key"
    if env_key.is_file():
        return env_key
    from_env = os.environ.get("SOPS_AGE_KEY_FILE")
    if from_env and Path(from_env).is_file():
        return Path(from_env)
    return None


def public_keys(key_file: Path, run: Run = subprocess.run) -> list[str]:
    """Read the public keys of an age key file with ``age-keygen -y``.

    Args:
        key_file: The private key file. Its content is never read here or logged.
        run: ``subprocess.run`` or a stand-in.

    Returns:
        One public key per identity in the file.

    Raises:
        SecretError: If age-keygen is missing, fails, or the file holds no identity.
    """
    tool = shutil.which("age-keygen")
    if tool is None:
        raise SecretError(
            "age-keygen not found. Install with: brew install age (macOS) "
            "or see https://github.com/FiloSottile/age"
        )
    try:
        result = run(  # fixed age-keygen argv, no shell
            [tool, "-y", str(key_file)],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SecretError(f"Failed to extract public key from {key_file.name}: {exc}") from None
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        raise SecretError(
            f"Failed to extract public key from {key_file.name}"
            + (f": {detail[-1]}" if detail else "")
        )
    keys = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    if not keys:
        raise SecretError(f"No age identity found in {key_file.name}")
    return keys


def generate_key_file(key_file: Path, run: Run = subprocess.run) -> str:
    """Generate an age key pair with ``age-keygen -o`` and return its public key.

    Args:
        key_file: Path where the private key is saved (mode 0600).
        run: ``subprocess.run`` or a stand-in.

    Returns:
        The public key, read back with ``age-keygen -y``.

    Raises:
        SecretError: If the file exists or key generation fails. No key file is left behind.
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
        run(  # fixed age-keygen argv, no shell
            [tool, "-o", str(key_file)],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
    except subprocess.CalledProcessError as exc:
        raise SecretError(f"Failed to generate age key: {exc.stderr}") from None
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SecretError(f"Failed to generate age key: {exc}") from None
    try:
        os.chmod(key_file, 0o600)
        keys = public_keys(key_file, run)
    except (OSError, SecretError):
        key_file.unlink(missing_ok=True)
        raise
    return keys[0]
