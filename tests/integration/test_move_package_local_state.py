"""Move a package between two local Terraform states with a real Terraform (#2025).

Uses ``terraform_data`` resources and the default local backend, so no provider is
downloaded, no network or credentials are involved and every file lives under ``tmp_path``.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from infrafoundry.core.exceptions import ConfigurationError
from infrafoundry.core.package_mover import PackageMover
from infrafoundry.core.runners.terraform_runner import TerraformRunner

pytestmark = pytest.mark.skipif(
    shutil.which("terraform") is None, reason="terraform binary is not installed"
)

PROVIDER = "fw-test"


def _resource(name: str) -> str:
    return f'resource "terraform_data" "{name}" {{}}\n'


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


def _apply(directory: Path, resources: list[str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "main.tf").write_text("".join(_resource(r) for r in resources))
    assert _terraform(directory, "init", "-input=false").returncode == 0
    applied = _terraform(directory, "apply", "-auto-approve", "-input=false")
    assert applied.returncode == 0, applied.stderr


def _build(tmp_path: Path, target_resources: list[str] | None) -> dict[str, Path]:
    config_dir = tmp_path / "config"
    package = config_dir / "envs" / "prod" / PROVIDER / "web-01"
    package.mkdir(parents=True)
    (package / "infrafoundry.yml").write_text(
        yaml.dump({"name": "web-01", "resources": ["vm.yaml"]})
    )
    (package / "vm.yaml").write_text(yaml.dump({"vm": [{"name": "web-01"}]}))
    (config_dir / "envs" / "staging").mkdir(parents=True)
    generated = tmp_path / "generated"
    source_dir = generated / "prod" / "terraform" / PROVIDER
    target_dir = generated / "staging" / "terraform" / PROVIDER
    _apply(source_dir, ["web_01", "db_01"])
    if target_resources is not None:
        _apply(target_dir, target_resources)
    return {
        "config": config_dir,
        "generated": generated,
        "package": package,
        "source_dir": source_dir,
        "target_dir": target_dir,
        "source_state": source_dir / "terraform.tfstate",
        "target_state": target_dir / "terraform.tfstate",
    }


@pytest.fixture(autouse=True)
def _tf_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("TF_IN_AUTOMATION", "1")


def _mover(paths: dict[str, Path], state_manager: MagicMock | None = None) -> PackageMover:
    return PackageMover(
        config_dir=paths["config"],
        generated_dir=paths["generated"],
        terraform_runner=TerraformRunner(),
        state_manager=state_manager or MagicMock(),
    )


def _snapshot(paths: dict[str, Path]) -> dict[str, bytes | None]:
    files = [
        paths["source_state"],
        paths["source_dir"] / "terraform.tfstate.backup",
        paths["target_state"],
        paths["target_dir"] / "terraform.tfstate.backup",
    ]
    return {str(f): f.read_bytes() if f.exists() else None for f in files}


def test_move_without_target_state_moves_only_the_package(tmp_path: Path) -> None:
    paths = _build(tmp_path, None)

    _mover(paths).execute("prod", "web-01", "staging")

    assert _addresses(paths["target_state"]) == ["terraform_data.web_01"]
    assert _addresses(paths["source_state"]) == ["terraform_data.db_01"]
    assert not paths["package"].exists()


def test_move_keeps_the_resources_of_an_existing_target_state(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])

    _mover(paths).execute("prod", "web-01", "staging")

    assert _addresses(paths["target_state"]) == ["terraform_data.other", "terraform_data.web_01"]
    assert _addresses(paths["source_state"]) == ["terraform_data.db_01"]


def test_moved_state_gives_a_clean_plan_on_both_sides(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])

    _mover(paths).execute("prod", "web-01", "staging")

    (paths["source_dir"] / "main.tf").write_text(_resource("db_01"))
    (paths["target_dir"] / "main.tf").write_text(_resource("other") + _resource("web_01"))
    for directory in (paths["source_dir"], paths["target_dir"]):
        plan = _terraform(directory, "plan", "-detailed-exitcode", "-input=false")
        assert plan.returncode == 0, plan.stdout + plan.stderr


def test_existing_backups_are_kept_and_hold_the_pre_move_states(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])
    source_before = paths["source_state"].read_bytes()
    target_before = paths["target_state"].read_bytes()

    _mover(paths).execute("prod", "web-01", "staging")

    assert (paths["source_dir"] / "terraform.tfstate.backup").read_bytes() == source_before
    assert (paths["target_dir"] / "terraform.tfstate.backup").read_bytes() == target_before


def test_dry_run_lists_the_address_moves_and_changes_nothing(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])
    before = _snapshot(paths)

    result = _mover(paths).execute("prod", "web-01", "staging", dry_run=True)

    assert any(
        "terraform state mv" in a and "terraform_data.web_01" in a for a in result["actions"]
    )
    assert not any("Copy state file" in a or "state rm" in a for a in result["actions"])
    assert _snapshot(paths) == before
    assert paths["package"].exists()


@pytest.mark.parametrize("target_resources", [None, ["other"]])
def test_failure_after_the_state_move_restores_both_states(
    tmp_path: Path, target_resources: list[str] | None
) -> None:
    paths = _build(tmp_path, target_resources)
    before = _snapshot(paths)
    state_manager = MagicMock()
    state_manager.initialize.side_effect = RuntimeError("db down")

    with pytest.raises(RuntimeError, match="db down"):
        _mover(paths, state_manager).execute("prod", "web-01", "staging")  # the DB step fails last

    assert _snapshot(paths) == before
    assert paths["package"].exists()


def test_failed_terraform_step_raises_and_changes_nothing(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])
    before = _snapshot(paths)
    runner = TerraformRunner()

    def _fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("terraform state mv exploded")

    runner.state_mv_files = _fail  # type: ignore[method-assign]
    mover = PackageMover(
        config_dir=paths["config"],
        generated_dir=paths["generated"],
        terraform_runner=runner,
        state_manager=MagicMock(),
    )

    with pytest.raises(RuntimeError, match="exploded"):
        mover.execute("prod", "web-01", "staging")

    assert _snapshot(paths) == before
    assert paths["package"].exists()
    assert not (paths["config"] / "envs" / "staging" / "web-01").exists()


def test_address_already_in_target_stops_the_move_before_any_change(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other", "web_01"])
    before = _snapshot(paths)

    with pytest.raises(ConfigurationError, match=r"terraform_data\.web_01.*already"):
        _mover(paths).execute("prod", "web-01", "staging")

    assert _snapshot(paths) == before
    assert paths["package"].exists()
    assert not (paths["config"] / "envs" / "staging" / "web-01").exists()


# State can hold secrets: files the move writes must not be wider than the state they replace.
POSIX_MODES = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits")


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@contextmanager
def _umask(mask: int) -> Iterator[None]:
    previous = os.umask(mask)
    try:
        yield
    finally:
        os.umask(previous)


@POSIX_MODES
def test_new_target_state_is_private_even_with_a_zero_umask(tmp_path: Path) -> None:
    paths = _build(tmp_path, None)
    assert not paths["target_state"].exists()

    with _umask(0):
        _mover(paths).execute("prod", "web-01", "staging")

    assert _mode(paths["target_state"]) == 0o600


@POSIX_MODES
def test_existing_target_state_keeps_its_mode(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])
    paths["target_state"].chmod(0o640)

    with _umask(0):
        _mover(paths).execute("prod", "web-01", "staging")

    assert _mode(paths["target_state"]) == 0o640


@POSIX_MODES
@pytest.mark.parametrize("state_mode", [0o600, 0o640])
def test_new_backup_is_no_wider_than_its_state(tmp_path: Path, state_mode: int) -> None:
    paths = _build(tmp_path, ["other"])
    backup = paths["target_dir"] / "terraform.tfstate.backup"
    backup.unlink(missing_ok=True)
    paths["target_state"].chmod(state_mode)

    with _umask(0):
        _mover(paths).execute("prod", "web-01", "staging")

    assert backup.exists()
    assert _mode(backup) & ~state_mode == 0
    assert _mode(backup) == 0o600  # 0600 masked with the state's mode, which holds 0600


@POSIX_MODES
def test_existing_backup_keeps_its_mode(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])
    backup = paths["target_dir"] / "terraform.tfstate.backup"
    backup.write_bytes(b"older backup")
    backup.chmod(0o640)

    with _umask(0):
        _mover(paths).execute("prod", "web-01", "staging")

    assert _mode(backup) == 0o640


@POSIX_MODES
@pytest.mark.parametrize("target_resources", [None, ["other"]])
def test_rollback_restores_modes_and_bytes_and_removes_new_files(
    tmp_path: Path, target_resources: list[str] | None
) -> None:
    paths = _build(tmp_path, target_resources)
    existing = [paths["source_state"]]
    if target_resources is not None:
        existing.append(paths["target_state"])
    for path in existing:
        path.chmod(0o640)
    before = _snapshot(paths)
    modes = {str(f): _mode(f) for f in existing}
    state_manager = MagicMock()
    state_manager.initialize.side_effect = RuntimeError("db down")

    with _umask(0), pytest.raises(RuntimeError, match="db down"):
        _mover(paths, state_manager).execute("prod", "web-01", "staging")

    assert _snapshot(paths) == before  # bytes of every file; new ones are gone
    assert {str(f): _mode(f) for f in existing} == modes


@POSIX_MODES
def test_scratch_directories_are_private(tmp_path: Path) -> None:
    paths = _build(tmp_path, ["other"])
    runner = TerraformRunner()
    real = runner.state_mv_files
    seen: list[int] = []

    def _spy(source: Path, target: Path, addresses: list[str], scratch_dir: Path) -> None:
        seen.append(_mode(scratch_dir))
        real(source, target, addresses, scratch_dir)

    runner.state_mv_files = _spy  # type: ignore[method-assign, assignment]
    mover = PackageMover(
        config_dir=paths["config"],
        generated_dir=paths["generated"],
        terraform_runner=runner,
        state_manager=MagicMock(),
    )

    with _umask(0):
        mover.execute("prod", "web-01", "staging")

    assert seen
    assert all(mode == 0o700 for mode in seen)
