"""CLI tests for ``foundry state backend validate`` S3 locking output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import CliRunner

from infrafoundry.cli.main import main


def _invoke(tmp_path: Path, s3: dict[str, Any]) -> tuple[int, str]:
    config_dir = tmp_path / "config"
    env_dir = config_dir / "dev"
    env_dir.mkdir(parents=True)
    settings = {
        "name": "dev",
        "backend": {
            "type": "s3",
            "s3": {
                "bucket": "example-tfstate-bucket",
                "key": "dev/terraform.tfstate",
                "region": "us-east-1",
                **s3,
            },
        },
    }
    (env_dir / "settings.yaml").write_text(yaml.dump(settings), encoding="utf-8")
    result = CliRunner().invoke(
        main, ["-c", str(config_dir), "state", "backend", "validate", "--env", "dev"]
    )
    return result.exit_code, result.output


@pytest.mark.unit
def test_lockfile_only(tmp_path: Path) -> None:
    code, out = _invoke(tmp_path, {"use_lockfile": True})
    assert code == 0
    assert "Using S3 lock file" in out
    assert "deprecated" not in out


@pytest.mark.unit
def test_dynamodb_only_notes_deprecation(tmp_path: Path) -> None:
    code, out = _invoke(tmp_path, {"dynamodb_table": "terraform-locks"})
    assert code == 0
    assert "terraform-locks" in out
    assert "deprecated" in out


@pytest.mark.unit
def test_neither_mode_recommends_lockfile(tmp_path: Path) -> None:
    code, out = _invoke(tmp_path, {})
    assert code == 0
    assert "Not supported" in out
    assert "use_lockfile" in out
