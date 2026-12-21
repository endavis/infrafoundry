"""Throwaway sops/age fixtures for the rotation tests. Never touches a real key or file."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

HAVE_TOOLS = all(shutil.which(t) for t in ("sops", "age-keygen"))


def clean_env(key_file: Path | None = None) -> dict[str, str]:
    """Return os.environ without any sops/age key variables, optionally with one key file."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("SOPS_AGE")}
    if key_file is not None:
        env["SOPS_AGE_KEY_FILE"] = str(key_file)
    return env


def make_key(path: Path) -> str:
    """Create a throwaway age key at ``path``; return its public key."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["age-keygen", "-o", str(path)], capture_output=True, check=True)
    out = subprocess.run(
        ["age-keygen", "-y", str(path)], capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


def encrypt(config: Path, file: Path) -> None:
    """Encrypt ``file`` in place using the creation rules of ``config``."""
    subprocess.run(
        ["sops", "--config", str(config), "-e", "-i", str(file)],
        capture_output=True,
        check=True,
        env=clean_env(),
        cwd=config.parent,
    )


def decrypt(file: Path, key_file: Path) -> subprocess.CompletedProcess[str]:
    """Decrypt ``file`` with only ``key_file``; return the completed process."""
    return subprocess.run(
        ["sops", "--decrypt", str(file)],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env(key_file),
    )


@dataclass
class Repo:
    """A throwaway configuration repository."""

    root: Path
    env_dir: Path
    old_key: Path
    old_pub: str
    other_key: Path
    other_pub: str
    sops_config: Path

    def key(self, name: str) -> tuple[Path, str]:
        """Create another throwaway key outside the repo."""
        path = self.root.parent / "keys" / name
        return path, make_key(path)


SENTINEL = "sentinel-value-1234"


def build_repo(tmp_path: Path, *, recipients_both: bool = False) -> Repo:
    """Build ``repo/envs/dev`` with SOPS files, a plain file and a catch-all ``.sops.yaml``.

    ``envs/dev/secrets.yaml`` and ``envs/dev/packages/web/secrets.json`` are encrypted;
    ``envs/prod/secrets.yaml`` is encrypted for the same rule (outside the environment).
    """
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    env_dir = root / "envs" / "dev"
    old_key = env_dir / "age.key"
    old_pub = make_key(old_key)
    other_key = tmp_path / "keys" / "other.key"
    other_pub = make_key(other_key)
    recips = f"{old_pub},{other_pub}" if recipients_both else old_pub
    config = root / ".sops.yaml"
    config.write_text(
        f"# keep this comment\ncreation_rules:\n  - path_regex: .*\n    age: {recips}\n",
        encoding="utf-8",
    )
    (env_dir / "packages" / "web").mkdir(parents=True)
    (root / "envs" / "prod").mkdir(parents=True)
    files = {
        env_dir / "secrets.yaml": f"variables:\n  token: {SENTINEL}\n",
        env_dir / "packages" / "web" / "secrets.json": f'{{"password": "{SENTINEL}-json"}}\n',
        env_dir / "packages" / "web" / "creds.env": f"KEY={SENTINEL}-env\n",
        root / "envs" / "prod" / "secrets.yaml": f"variables:\n  token: {SENTINEL}-prod\n",
    }
    for path, text in files.items():
        path.write_text(text, encoding="utf-8")
        encrypt(config, path)
    (env_dir / "plain.yaml").write_text("name: example\nsops: not-a-sops-file\n", encoding="utf-8")
    return Repo(root, env_dir, old_key, old_pub, other_key, other_pub, config)


def snapshot(root: Path) -> dict[str, bytes]:
    """Map every file under ``root`` (not .git) to its bytes."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }
