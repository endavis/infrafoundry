"""``foundry secrets rotate``: dry run, failures, closing steps (fake sops and age)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.secrets.rotation import SecretsRotator
from tests.unit.core.secrets.test_rotation_mocked import NEW, OLD, Env, sops_text

pytestmark = pytest.mark.unit

_CLI = "infrafoundry.cli.commands.secrets.secrets"


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SOPS_AGE_KEY", "SOPS_AGE_KEY_FILE", "SOPS_AGE_KEY_CMD"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")


def invoke(env: Env, tmp_path: Path, *args: str) -> Any:
    def build(secrets_dir: Path) -> SecretsRotator:
        return SecretsRotator(secrets_dir, run=env.run, key_dir=tmp_path / "home" / "keys")

    with (
        patch(f"{_CLI}.SecretsRotator", side_effect=build),
        patch("infrafoundry.cli.main._load_env_credentials"),
    ):
        return CliRunner().invoke(
            main,
            ["--config-dir", str(env.root), "secrets", "rotate", "--env", "dev", *args],
        )


def test_dry_run_prints_the_plan_and_writes_nothing(tmp_path: Path) -> None:
    env = Env(tmp_path)
    before = env.snapshot()

    result = invoke(env, tmp_path, "--generate-new-key", "--dry-run")

    assert result.exit_code == 0, result.output
    assert "DRY RUN" in result.output
    assert "secrets.yaml" in result.output
    assert ".sops.yaml" in result.output
    assert env.snapshot() == before
    assert not (tmp_path / "home" / "keys").exists()
    assert not any("rotate" in c for c in env.run.calls if len(c) > 1 and c[1] == "rotate")


def test_success_prints_next_steps_and_history_warning(tmp_path: Path) -> None:
    env = Env(tmp_path)

    result = invoke(env, tmp_path, "--new-key-file", str(env.new_key))

    assert result.exit_code == 0, result.output
    assert NEW in result.output
    assert str(env.new_key) in result.output
    assert "age.key" in result.output
    assert "nothing was committed" in result.output
    assert "old git history" in result.output.lower() or "old key still reads" in result.output


def test_failure_exits_non_zero_and_restores(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.run.fail_rotate_at = 2
    before = env.snapshot()

    result = invoke(env, tmp_path, "--new-key-file", str(env.new_key))

    assert result.exit_code != 0
    assert "Rotation failed" in result.output
    assert env.snapshot() == before


def test_refusal_exits_non_zero(tmp_path: Path) -> None:
    env = Env(tmp_path)
    (env.dir / "age.key").unlink()

    result = invoke(env, tmp_path, "--generate-new-key")

    assert result.exit_code != 0
    assert "No old age key" in result.output


def test_key_options_are_exclusive(tmp_path: Path) -> None:
    env = Env(tmp_path)

    neither = invoke(env, tmp_path)
    both = invoke(env, tmp_path, "--generate-new-key", "--new-key-file", str(env.new_key))

    assert neither.exit_code != 0 and "Must specify" in neither.output
    assert both.exit_code != 0 and "Cannot specify both" in both.output


def test_missing_environment(tmp_path: Path) -> None:
    env = Env(tmp_path)
    runner_result = CliRunner().invoke(
        main,
        [
            "--config-dir",
            str(env.root),
            "secrets",
            "rotate",
            "--env",
            "nope",
            "--dry-run",
            "--generate-new-key",
        ],
    )
    assert runner_result.exit_code != 0
    assert "not found" in runner_result.output


def test_files_left_behind_are_listed_with_the_finishing_command(tmp_path: Path) -> None:
    env = Env(tmp_path)

    result = invoke(env, tmp_path, "--new-key-file", str(env.new_key), "--files", "secrets.yaml")

    assert result.exit_code == 0, result.output
    assert "Still encrypted for the old key" in result.output
    assert "pkg/secrets.yaml" in result.output
    assert "Finish with" in result.output


@pytest.mark.parametrize("extra", [(), ("--dry-run",)])
def test_unreadable_files_and_leftover_rules_are_printed(
    tmp_path: Path, extra: tuple[str, ...]
) -> None:
    env = Env(tmp_path)
    (env.dir / "broken.yaml").write_text("a: ENC[AES256_GCM,data:x]\n  b: : [\n", encoding="utf-8")
    with env.config.open("a", encoding="utf-8") as handle:
        handle.write(f"  - path_regex: other/.*\n    age: {OLD}\n")

    result = invoke(env, tmp_path, "--new-key-file", str(env.new_key), *extra)

    assert result.exit_code == 0, result.output
    assert "NOT rotated" in result.output
    assert "broken.yaml" in result.output
    assert "still list the old key" in result.output
    assert "(rule 1)" in result.output


@pytest.mark.parametrize("extra", [(), ("--dry-run",)])
def test_files_of_other_environments_come_with_a_key_warning(
    tmp_path: Path, extra: tuple[str, ...]
) -> None:
    env = Env(tmp_path)
    other = env.root / "envs" / "prod" / "secrets.yaml"
    other.parent.mkdir()
    other.write_text(sops_text(OLD), encoding="utf-8")

    result = invoke(env, tmp_path, "--new-key-file", str(env.new_key), *extra)

    assert result.exit_code == 0, result.output
    assert "../prod/secrets.yaml" in result.output
    assert "need the new key too" in result.output
