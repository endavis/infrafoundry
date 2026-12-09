"""Move a package between two backend-held states with a real Terraform (#1862).

Uses ``terraform_data`` resources and the ``local`` backend with an explicit path, so no
provider is downloaded, no network or credentials are involved and every file lives under
``tmp_path``. The path-based local backend is what makes ``terraform.tfstate`` absent from
the provider directory, which is how the mover recognises a backend-held state.
"""

import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from infrafoundry.core.package_mover import PackageMover
from infrafoundry.core.runners.terraform_runner import TerraformRunner

pytestmark = pytest.mark.skipif(
    shutil.which("terraform") is None, reason="terraform binary is not installed"
)

PROVIDER = "fw-test"


def _resource(name: str) -> str:
    return f'resource "terraform_data" "{name}" {{}}\n'


def _backend_tf(path: Path) -> str:
    return f'terraform {{\n  backend "local" {{\n    path = "{path.as_posix()}"\n  }}\n}}\n'


def _terraform(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # fixed argv, tmp_path directories, no shell
        ["terraform", *args],  # the test is skipped unless terraform is on PATH
        cwd=directory,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )


def _addresses(state_path: Path) -> list[str]:
    document = json.loads(state_path.read_text(encoding="utf-8"))
    return sorted(f"{r['type']}.{r['name']}" for r in document["resources"])


class _LocalPathBackend:
    """A ``TargetBackend`` that renders a local-backend ``backend.tf`` with a fixed path."""

    def __init__(self, state_path: Path) -> None:
        self.state_path = state_path

    def describe(self, env: str, provider: str) -> str | None:
        return f"local:{self.state_path.as_posix()}"

    def render(self, env: str, provider: str, directory: Path) -> bool:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "backend.tf").write_text(_backend_tf(self.state_path))
        return True


@pytest.fixture
def layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Two environments, each with state in its own backend file, one resource shared out."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("TF_IN_AUTOMATION", "1")
    config_dir = tmp_path / "config"
    package = config_dir / "envs" / "prod" / PROVIDER / "web-01"
    package.mkdir(parents=True)
    (package / "infrafoundry.yml").write_text(
        yaml.dump({"name": "web-01", "resources": ["vm.yaml"]})
    )
    (package / "vm.yaml").write_text(yaml.dump({"vm": [{"name": "web-01"}]}))
    (config_dir / "envs" / "staging").mkdir(parents=True)

    generated = tmp_path / "generated"
    paths = {
        "config": config_dir,
        "generated": generated,
        "package": package,
        "source_dir": generated / "prod" / "terraform" / PROVIDER,
        "target_dir": generated / "staging" / "terraform" / PROVIDER,
        "source_state": tmp_path / "backends" / "prod.tfstate",
        "target_state": tmp_path / "backends" / "staging.tfstate",
    }
    (tmp_path / "backends").mkdir()
    for side, resources in (("source", ["web_01", "db_01"]), ("target", ["other"])):
        directory = paths[f"{side}_dir"]
        directory.mkdir(parents=True)
        (directory / "backend.tf").write_text(_backend_tf(paths[f"{side}_state"]))
        (directory / "main.tf").write_text("".join(_resource(r) for r in resources))
        assert _terraform(directory, "init", "-input=false").returncode == 0
        applied = _terraform(directory, "apply", "-auto-approve", "-input=false")
        assert applied.returncode == 0, applied.stderr
    return paths


def _mover(paths: dict[str, Path]) -> PackageMover:
    return PackageMover(
        config_dir=paths["config"],
        generated_dir=paths["generated"],
        terraform_runner=TerraformRunner(),
        state_manager=MagicMock(),
        target_backend=_LocalPathBackend(paths["target_state"]),
    )


def test_dry_run_changes_nothing(layout: dict[str, Path]) -> None:
    before = {k: layout[k].read_bytes() for k in ("source_state", "target_state")}

    result = _mover(layout).execute("prod", "web-01", "staging", dry_run=True)

    assert [m["address"] for m in result["state_moves"]] == ["terraform_data.web_01"]
    assert {k: layout[k].read_bytes() for k in before} == before
    assert layout["package"].exists()


def test_move_leaves_both_environments_with_a_clean_plan(layout: dict[str, Path]) -> None:
    result = _mover(layout).execute("prod", "web-01", "staging")

    assert result["state_move_count"] == 1
    assert _addresses(layout["target_state"]) == ["terraform_data.other", "terraform_data.web_01"]
    assert _addresses(layout["source_state"]) == ["terraform_data.db_01"]
    assert not layout["package"].exists()

    # the config follows the state: web_01 now belongs to the staging configuration
    (layout["source_dir"] / "main.tf").write_text(_resource("db_01"))
    (layout["target_dir"] / "main.tf").write_text(_resource("other") + _resource("web_01"))
    for directory in (layout["source_dir"], layout["target_dir"]):
        plan = _terraform(directory, "plan", "-detailed-exitcode", "-input=false")
        assert plan.returncode == 0, plan.stdout + plan.stderr
