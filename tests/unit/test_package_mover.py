"""Unit tests for PackageMover."""

import shutil
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yaml

from infrafoundry.core.exceptions import (
    ConfigurationError,
    EnvironmentNotFoundError,
    PackageMoveRollbackError,
    PackageNotFoundError,
    TerraformError,
)
from infrafoundry.core.package_mover import PackageMover
from tests.helpers.fake_state_runner import FakeStateRunner, resource_names, state_doc


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    """Create a config directory structure."""
    envs = tmp_path / "envs"
    envs.mkdir()
    return tmp_path


@pytest.fixture
def generated_dir(tmp_path: Path) -> Path:
    """Create a generated directory."""
    gen = tmp_path / "generated"
    gen.mkdir()
    return gen


@pytest.fixture
def mock_terraform_runner() -> MagicMock:
    """Create a mock terraform runner."""
    return MagicMock()


@pytest.fixture
def mover(config_dir: Path, generated_dir: Path, mock_terraform_runner: MagicMock) -> PackageMover:
    """Create a PackageMover instance."""
    return PackageMover(
        config_dir=config_dir,
        generated_dir=generated_dir,
        terraform_runner=mock_terraform_runner,
    )


def _create_package(
    envs_dir: Path,
    env_name: str,
    package_name: str,
    provider: str | None = None,
    provider_subdir: str | None = None,
    resources: list[str] | None = None,
) -> Path:
    """Create a package directory with manifest.

    Args:
        envs_dir: Path to envs/ directory
        env_name: Environment name
        package_name: Package name
        provider: Provider to set in manifest (None to omit)
        provider_subdir: Provider subdirectory name (None for env root)
        resources: List of resource filenames to list in manifest

    Returns:
        Path to the created package directory
    """
    if provider_subdir:
        pkg_dir = envs_dir / env_name / provider_subdir / package_name
    else:
        pkg_dir = envs_dir / env_name / package_name
    pkg_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, Any] = {"name": package_name}
    if provider:
        manifest["provider"] = provider
    if resources:
        manifest["resources"] = resources

    (pkg_dir / "infrafoundry.yml").write_text(yaml.dump(manifest))
    return pkg_dir


def _create_resource_file(pkg_dir: Path, filename: str, resources: list[dict[str, Any]]) -> None:
    """Create a resource YAML file with provider-centric format."""
    stem = Path(filename).stem
    data = {stem: resources}
    (pkg_dir / filename).write_text(yaml.dump(data))


def _local_setup(
    config_dir: Path,
    generated_dir: Path,
    source_names: list[str],
    target_names: list[str] | None,
    *,
    vms: list[str] | None = None,
) -> tuple[PackageMover, FakeStateRunner, Path, Path, Path]:
    """Build a package plus local source (and optional target) states and a fake runner."""
    pkg = _create_package(
        config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox", resources=["vm.yaml"]
    )
    _create_resource_file(pkg, "vm.yaml", [{"name": n} for n in vms or ["web-01"]])
    (config_dir / "envs" / "staging").mkdir(parents=True)
    source_tf = generated_dir / "prod" / "terraform" / "proxmox"
    source_tf.mkdir(parents=True)
    (source_tf / "terraform.tfstate").write_text(state_doc(source_names))
    target_tf = generated_dir / "staging" / "terraform" / "proxmox"
    if target_names is not None:
        target_tf.mkdir(parents=True)
        (target_tf / "terraform.tfstate").write_text(state_doc(target_names, lineage="lineage-b"))
    fake = FakeStateRunner({})
    fake.runner.state_list.return_value = [f"terraform_data.{n}" for n in source_names]
    mover = PackageMover(
        config_dir=config_dir, generated_dir=generated_dir, terraform_runner=fake.runner
    )
    return mover, fake, pkg, source_tf, target_tf


class TestFindPackage:
    """Tests for PackageMover.find_package."""

    def test_find_in_provider_subdir(self, mover: PackageMover, config_dir: Path) -> None:
        """find_package locates a package nested under a provider directory."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        path, provider = mover.find_package("prod", "my-cluster")
        assert path.name == "my-cluster"
        assert provider == "proxmox"

    def test_find_at_env_root(self, mover: PackageMover, config_dir: Path) -> None:
        """find_package locates a package at the environment root."""
        _create_package(config_dir / "envs", "prod", "my-pkg", provider="opnsense")
        path, provider = mover.find_package("prod", "my-pkg")
        assert path.name == "my-pkg"
        assert provider == "opnsense"

    def test_env_root_missing_provider_raises(self, mover: PackageMover, config_dir: Path) -> None:
        """find_package raises when env root package has no provider in manifest."""
        _create_package(config_dir / "envs", "prod", "orphan")
        with pytest.raises(PackageNotFoundError, match="no provider field"):
            mover.find_package("prod", "orphan")

    def test_missing_package_raises(self, mover: PackageMover, config_dir: Path) -> None:
        """find_package raises PackageNotFoundError for non-existent package."""
        (config_dir / "envs" / "prod").mkdir(parents=True)
        with pytest.raises(PackageNotFoundError, match="not found"):
            mover.find_package("prod", "nonexistent")

    def test_missing_env_raises(self, mover: PackageMover) -> None:
        """find_package raises EnvironmentNotFoundError for missing env."""
        with pytest.raises(EnvironmentNotFoundError):
            mover.find_package("missing-env", "pkg")


def _make_remote(tf_dir: Path, initialised: bool) -> None:
    """Turn a terraform dir into a remote-backed one (no local state)."""
    tf_dir.mkdir(parents=True, exist_ok=True)
    (tf_dir / "terraform.tfstate").unlink(missing_ok=True)
    (tf_dir / "backend.tf").write_text('terraform {\n  backend "s3" {}\n}\n')
    if initialised:
        (tf_dir / ".terraform").mkdir(exist_ok=True)
        (tf_dir / ".terraform" / "terraform.tfstate").write_text('{"backend": {"type": "s3"}}')


class TestGetTerraformAddresses:
    """Tests for PackageMover.get_terraform_addresses."""

    def test_matches_resource_names(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """get_terraform_addresses matches resource names to state addresses."""
        pkg = _create_package(
            config_dir / "envs",
            "prod",
            "my-cluster",
            provider_subdir="proxmox",
            resources=["vm.yaml"],
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "web-01"}, {"name": "db-01"}])

        tf_dir = generated_dir / "prod" / "terraform" / "proxmox"
        tf_dir.mkdir(parents=True)
        (tf_dir / "terraform.tfstate").write_text("{}")

        mock_terraform_runner.state_list.return_value = [
            "proxmox_virtual_environment_vm.web_01",
            "proxmox_virtual_environment_vm.db_01",
            "proxmox_virtual_environment_vm.other_node",
        ]

        addresses = mover.get_terraform_addresses("prod", "proxmox", pkg)
        assert "proxmox" in addresses
        assert "proxmox_virtual_environment_vm.web_01" in addresses["proxmox"]
        assert "proxmox_virtual_environment_vm.db_01" in addresses["proxmox"]
        assert "proxmox_virtual_environment_vm.other_node" not in addresses["proxmox"]

    def test_matches_prefixed_names(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """get_terraform_addresses handles prefixed terraform names."""
        pkg = _create_package(
            config_dir / "envs", "prod", "aiqum", provider_subdir="proxmox", resources=["vm.yaml"]
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "aiqum"}])

        tf_dir = generated_dir / "prod" / "terraform" / "proxmox"
        tf_dir.mkdir(parents=True)
        (tf_dir / "terraform.tfstate").write_text("{}")

        mock_terraform_runner.state_list.return_value = [
            "proxmox_virtual_environment_vm.ova_vm_aiqum",
        ]

        addresses = mover.get_terraform_addresses("prod", "proxmox", pkg)
        assert "proxmox" in addresses
        assert "proxmox_virtual_environment_vm.ova_vm_aiqum" in addresses["proxmox"]

    def test_no_state_file_returns_empty(self, mover: PackageMover, config_dir: Path) -> None:
        """get_terraform_addresses returns empty list when no state file exists."""
        pkg = _create_package(
            config_dir / "envs",
            "prod",
            "my-cluster",
            provider_subdir="proxmox",
            resources=["vm.yaml"],
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "web-01"}])

        addresses = mover.get_terraform_addresses("prod", "proxmox", pkg)
        assert addresses == {}

    def _setup(
        self, config_dir: Path, generated_dir: Path, name: str, state: list[str], runner: MagicMock
    ) -> tuple[Path, Path]:
        pkg = _create_package(
            config_dir / "envs", "prod", name, provider_subdir="proxmox", resources=["vm.yaml"]
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": name}])
        tf_dir = generated_dir / "prod" / "terraform" / "proxmox"
        tf_dir.mkdir(parents=True)
        (tf_dir / "terraform.tfstate").write_text("{}")
        runner.state_list.return_value = state
        return pkg, tf_dir

    def test_suffix_of_other_resource_not_matched(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """A name that merely ends in _<resource> is not taken for the resource (#1860)."""
        pkg, _ = self._setup(
            config_dir,
            generated_dir,
            "test",
            [
                "proxmox_virtual_environment_vm.ova_vm_test",
                "proxmox_virtual_environment_vm.ova_vm_fw_test",
                "proxmox_virtual_environment_vm.test",
            ],
            mock_terraform_runner,
        )
        addresses = mover.get_terraform_addresses("prod", "proxmox", pkg)
        assert addresses == {
            "proxmox": [
                "proxmox_virtual_environment_vm.ova_vm_test",
                "proxmox_virtual_environment_vm.test",
            ]
        }

    def test_unknown_prefix_not_matched(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """An unknown-prefix suffix does not match."""
        pkg, _ = self._setup(
            config_dir,
            generated_dir,
            "web-01",
            ["proxmox_virtual_environment_vm.foo_web_01"],
            mock_terraform_runner,
        )
        assert mover.get_terraform_addresses("prod", "proxmox", pkg) == {}

    def test_initialised_remote_backed_dir_is_scanned(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """A directory with backend.tf and an initialised backend is scanned."""
        pkg, tf_dir = self._setup(
            config_dir,
            generated_dir,
            "web-01",
            ["proxmox_virtual_environment_vm.web_01"],
            mock_terraform_runner,
        )
        _make_remote(tf_dir, initialised=True)
        addresses = mover.get_terraform_addresses("prod", "proxmox", pkg)
        assert addresses == {"proxmox": ["proxmox_virtual_environment_vm.web_01"]}


class TestExecute:
    """Tests for PackageMover.execute."""

    def test_dry_run_returns_actions(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() with dry_run returns planned actions without modifying filesystem."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        result = mover.execute("prod", "my-cluster", "staging", dry_run=True)

        assert result["dry_run"] is True
        assert len(result["actions"]) > 0
        # Source should still exist
        assert (config_dir / "envs" / "prod" / "proxmox" / "my-cluster").exists()
        # Target should not exist
        assert not (config_dir / "envs" / "staging" / "my-cluster").exists()

    def test_moves_config_dir(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() moves the config directory to the target environment."""
        pkg = _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        result = mover.execute("prod", "my-cluster", "staging")

        assert result["dry_run"] is False
        assert not pkg.exists()
        assert (config_dir / "envs" / "staging" / "my-cluster" / "infrafoundry.yml").exists()

    def test_adds_provider_field(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() adds provider field to manifest when missing."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        mover.execute("prod", "my-cluster", "staging")

        manifest_text = (
            config_dir / "envs" / "staging" / "my-cluster" / "infrafoundry.yml"
        ).read_text()
        assert "provider: proxmox" in manifest_text

    def test_skips_provider_field_when_present(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() does not duplicate provider field when already present."""
        _create_package(
            config_dir / "envs", "prod", "my-cluster", provider="proxmox", provider_subdir="proxmox"
        )
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        mover.execute("prod", "my-cluster", "staging")

        manifest_text = (
            config_dir / "envs" / "staging" / "my-cluster" / "infrafoundry.yml"
        ).read_text()
        assert manifest_text.count("provider:") == 1

    def test_moves_only_the_package_addresses_without_target_state(
        self, config_dir: Path, generated_dir: Path
    ) -> None:
        """With no target state, only the package's address reaches the new target file."""
        mover, fake, _, source_tf, target_tf = _local_setup(
            config_dir, generated_dir, ["web_01", "db_01"], None
        )

        mover.execute("prod", "my-cluster", "staging")

        assert resource_names((target_tf / "terraform.tfstate").read_text()) == ["web_01"]
        assert resource_names((source_tf / "terraform.tfstate").read_text()) == ["db_01"]
        fake.runner.state_rm.assert_not_called()

    def test_target_state_keeps_its_resources_and_gains_the_package(
        self, config_dir: Path, generated_dir: Path
    ) -> None:
        """A target that has its own state keeps its resources and gains the package's."""
        mover, _, _, source_tf, target_tf = _local_setup(
            config_dir, generated_dir, ["web_01", "db_01"], ["other"]
        )

        mover.execute("prod", "my-cluster", "staging")

        assert resource_names((target_tf / "terraform.tfstate").read_text()) == [
            "other",
            "web_01",
        ]
        assert resource_names((source_tf / "terraform.tfstate").read_text()) == ["db_01"]

    def test_moves_each_matched_address(self, config_dir: Path, generated_dir: Path) -> None:
        """execute() runs terraform state mv for each matched resource address."""
        mover, fake, _, _, _ = _local_setup(
            config_dir, generated_dir, ["web_01", "db_01"], None, vms=["web-01", "db-01"]
        )

        mover.execute("prod", "my-cluster", "staging")

        moved = [c.args[2] for c in fake.runner.state_mv_files.call_args_list]
        assert moved == [["terraform_data.web_01", "terraform_data.db_01"]]
        fake.runner.state_rm.assert_not_called()

    def test_removes_source_directory(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() removes the source config directory after move."""
        pkg = _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        mover.execute("prod", "my-cluster", "staging")

        assert not pkg.exists()

    def test_create_env_creates_target(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() with create_env creates the target environment directory."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        mock_terraform_runner.state_list.return_value = []

        mover.execute("prod", "my-cluster", "new-env", create_env=True)

        assert (config_dir / "envs" / "new-env").exists()
        assert (config_dir / "envs" / "new-env" / "my-cluster" / "infrafoundry.yml").exists()

    def test_missing_target_without_create_env_raises(
        self, mover: PackageMover, config_dir: Path
    ) -> None:
        """execute() raises when target env doesn't exist and create_env is False."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")

        with pytest.raises(EnvironmentNotFoundError, match="Use --create-env"):
            mover.execute("prod", "my-cluster", "nonexistent")

    def test_target_already_exists_raises(self, mover: PackageMover, config_dir: Path) -> None:
        """execute() raises when target package directory already exists."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        # Create conflicting target
        target = config_dir / "envs" / "staging" / "my-cluster"
        target.mkdir(parents=True)

        with pytest.raises(ConfigurationError, match="already exists"):
            mover.execute("prod", "my-cluster", "staging")

    def test_no_state_file_config_only_move(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() handles packages with no terraform state (config-only move)."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        result = mover.execute("prod", "my-cluster", "staging")

        assert result["state_addresses"] == {}
        assert (config_dir / "envs" / "staging" / "my-cluster" / "infrafoundry.yml").exists()

    def test_remote_backed_with_matches_moves_state(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """Remote state on both sides: dry run lists the moves, a real run pulls, moves, pushes."""
        pkg = _create_package(
            config_dir / "envs", "prod", "web-01", provider_subdir="proxmox", resources=["vm.yaml"]
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "web-01"}])
        (config_dir / "envs" / "staging").mkdir(parents=True)
        source_tf = generated_dir / "prod" / "terraform" / "proxmox"
        target_tf = generated_dir / "staging" / "terraform" / "proxmox"
        _make_remote(source_tf, initialised=True)
        _make_remote(target_tf, initialised=True)
        fake = FakeStateRunner(
            {
                source_tf: state_doc(["web_01", "db_01"], serial=4, lineage="src"),
                target_tf: state_doc(["other"], serial=2, lineage="tgt"),
            }
        )
        mover._terraform_runner = fake.runner
        fake.runner.state_list.return_value = ["terraform_data.web_01", "terraform_data.db_01"]

        dry = mover.execute("prod", "web-01", "staging", dry_run=True)

        assert dry["state_moves"] == [
            {
                "provider": "proxmox",
                "address": "terraform_data.web_01",
                "source": "remote",
                "target": "existing backend.tf",
            }
        ]
        assert any("terraform state mv" in a for a in dry["actions"])
        assert pkg.exists()
        assert not (config_dir / "envs" / "staging" / "web-01").exists()
        fake.runner.state_pull.assert_not_called()
        fake.runner.state_push.assert_not_called()

        result = mover.execute("prod", "web-01", "staging")

        assert result["state_move_count"] == 1
        assert [d for d, _ in fake.pushes] == [target_tf, source_tf]
        assert resource_names(fake.backends[target_tf]) == ["other", "web_01"]
        assert resource_names(fake.backends[source_tf]) == ["db_01"]
        fake.runner.state_rm.assert_not_called()
        assert not pkg.exists()

    def test_remote_target_rendered_and_rolled_back_on_failure(
        self,
        config_dir: Path,
        generated_dir: Path,
    ) -> None:
        """A local source moves into a remote target; a failed push undoes everything."""
        pkg = _create_package(
            config_dir / "envs", "prod", "web-01", provider_subdir="proxmox", resources=["vm.yaml"]
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "web-01"}])
        (config_dir / "envs" / "staging").mkdir(parents=True)
        source_tf = generated_dir / "prod" / "terraform" / "proxmox"
        target_tf = generated_dir / "staging" / "terraform" / "proxmox"
        source_tf.mkdir(parents=True)
        original = state_doc(["web_01", "db_01"], serial=4, lineage="src")
        (source_tf / "terraform.tfstate").write_text(original)
        fake = FakeStateRunner({target_tf: state_doc(["other"], serial=2, lineage="tgt")})
        fake.runner.state_list.return_value = ["terraform_data.web_01"]
        target_backend = MagicMock()
        target_backend.describe.return_value = "s3:example-tfstate/staging/terraform.tfstate"

        def render(env: str, provider: str, directory: Path) -> bool:
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "backend.tf").write_text("terraform {}\n")
            return True

        target_backend.render.side_effect = render
        mover = PackageMover(
            config_dir=config_dir,
            generated_dir=generated_dir,
            terraform_runner=fake.runner,
            target_backend=target_backend,
        )
        fake.fail_push_at = 0

        with pytest.raises(TerraformError, match="push refused"):
            mover.execute("prod", "web-01", "staging")

        target_backend.render.assert_called_once_with("staging", "proxmox", target_tf)
        assert (source_tf / "terraform.tfstate").read_text() == original
        assert resource_names(fake.backends[target_tf]) == ["other"]
        assert not (target_tf / "backend.tf").exists()
        assert pkg.exists()
        assert not (config_dir / "envs" / "staging" / "web-01").exists()

    def test_remote_target_move_succeeds_with_local_source(
        self,
        config_dir: Path,
        generated_dir: Path,
    ) -> None:
        """A local source and a remote target: target pushed, source file rewritten."""
        pkg = _create_package(
            config_dir / "envs", "prod", "web-01", provider_subdir="proxmox", resources=["vm.yaml"]
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "web-01"}])
        (config_dir / "envs" / "staging").mkdir(parents=True)
        source_tf = generated_dir / "prod" / "terraform" / "proxmox"
        target_tf = generated_dir / "staging" / "terraform" / "proxmox"
        source_tf.mkdir(parents=True)
        (source_tf / "terraform.tfstate").write_text(state_doc(["web_01", "db_01"]))
        fake = FakeStateRunner({target_tf: ""})
        fake.runner.state_list.return_value = ["terraform_data.web_01"]
        target_backend = MagicMock()
        target_backend.describe.return_value = "s3:example-tfstate/key"
        mover = PackageMover(
            config_dir=config_dir,
            generated_dir=generated_dir,
            terraform_runner=fake.runner,
            target_backend=target_backend,
        )

        result = mover.execute("prod", "web-01", "staging")

        assert result["state_moves"][0]["target"] == "s3:example-tfstate/key"
        assert resource_names(fake.backends[target_tf]) == ["web_01"]
        assert resource_names((source_tf / "terraform.tfstate").read_text()) == ["db_01"]
        assert not (
            generated_dir / "staging" / "terraform" / "proxmox" / "terraform.tfstate"
        ).exists()
        fake.runner.state_rm.assert_not_called()

    def test_mixed_local_and_remote_providers(
        self,
        config_dir: Path,
        generated_dir: Path,
    ) -> None:
        """One provider moves remotely, the other between local files."""
        pkg = _create_package(
            config_dir / "envs", "prod", "web-01", provider_subdir="proxmox", resources=["vm.yaml"]
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "web-01"}])
        (config_dir / "envs" / "staging").mkdir(parents=True)
        remote_src = generated_dir / "prod" / "terraform" / "proxmox"
        remote_tgt = generated_dir / "staging" / "terraform" / "proxmox"
        local_src = generated_dir / "prod" / "terraform" / "opnsense"
        local_src.mkdir(parents=True)
        (local_src / "terraform.tfstate").write_text(state_doc(["web_01", "keep_me"]))
        _make_remote(remote_src, initialised=True)
        _make_remote(remote_tgt, initialised=True)
        fake = FakeStateRunner(
            {remote_src: state_doc(["web_01"], lineage="a"), remote_tgt: state_doc([], lineage="b")}
        )
        fake.runner.state_list.return_value = ["terraform_data.web_01"]
        mover = PackageMover(
            config_dir=config_dir, generated_dir=generated_dir, terraform_runner=fake.runner
        )

        result = mover.execute("prod", "web-01", "staging")

        assert sorted(result["state_addresses"]) == ["opnsense", "proxmox"]
        assert result["state_move_count"] == 2
        fake.runner.state_rm.assert_not_called()
        local_tgt = generated_dir / "staging" / "terraform" / "opnsense" / "terraform.tfstate"
        assert resource_names(local_tgt.read_text()) == ["web_01"]
        assert resource_names((local_src / "terraform.tfstate").read_text()) == ["keep_me"]

    def test_uninitialised_remote_backed_refused(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """An uninitialised remote-backed directory is refused and not listed."""
        _create_package(config_dir / "envs", "prod", "web-01", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        _make_remote(generated_dir / "prod" / "terraform" / "proxmox", initialised=False)

        with pytest.raises(ConfigurationError, match="not initialised"):
            mover.execute("prod", "web-01", "staging")

        mock_terraform_runner.state_list.assert_not_called()
        assert not (config_dir / "envs" / "staging" / "web-01").exists()

    def test_remote_backed_without_matches_is_config_only(
        self,
        mover: PackageMover,
        config_dir: Path,
        generated_dir: Path,
        mock_terraform_runner: MagicMock,
    ) -> None:
        """An initialised remote-backed provider with no matches moves config only."""
        _create_package(config_dir / "envs", "prod", "web-01", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        _make_remote(generated_dir / "prod" / "terraform" / "proxmox", initialised=True)
        mock_terraform_runner.state_list.return_value = ["proxmox_virtual_environment_vm.other"]

        dry = mover.execute("prod", "web-01", "staging", dry_run=True)
        assert not any("No source terraform state file found" in a for a in dry["actions"])

        result = mover.execute("prod", "web-01", "staging")
        assert result["state_addresses"] == {}
        assert (config_dir / "envs" / "staging" / "web-01" / "infrafoundry.yml").exists()

    def test_state_db_update_called(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """execute() attempts to update the state DB."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        with patch.object(mover, "_update_state_db", return_value=True) as mock_db:
            mover.execute("prod", "my-cluster", "staging")
            mock_db.assert_called_once_with(
                "prod",
                "staging",
                "proxmox",
                "my-cluster",
                resource_names=["my-cluster"],
                providers=["proxmox"],
            )


class TestAddProviderToManifest:
    """Tests for the _add_provider_to_manifest helper."""

    def test_inserts_after_name(self, tmp_path: Path) -> None:
        """Provider field is inserted after the name line."""
        manifest = tmp_path / "infrafoundry.yml"
        manifest.write_text("name: my-cluster\nvariables:\n  foo: bar\n")

        mover = PackageMover(config_dir=tmp_path, generated_dir=tmp_path)
        mover._add_provider_to_manifest(manifest, "proxmox")

        lines = manifest.read_text().splitlines()
        assert lines[0] == "name: my-cluster"
        assert lines[1] == "provider: proxmox"
        assert lines[2] == "variables:"


class TestExtractResourceNames:
    """Tests for resource name extraction from YAML files."""

    def test_provider_centric_format(self, tmp_path: Path, config_dir: Path) -> None:
        """Extracts names from provider-centric resource format."""
        pkg = _create_package(
            config_dir / "envs",
            "prod",
            "test-pkg",
            provider_subdir="proxmox",
            resources=["vm.yaml"],
        )
        _create_resource_file(pkg, "vm.yaml", [{"name": "web-01"}, {"name": "db-01"}])

        mover = PackageMover(config_dir=config_dir, generated_dir=tmp_path)
        manifest = mover._parse_manifest(pkg / "infrafoundry.yml")
        names = mover._extract_resource_names(pkg, manifest)
        assert "web-01" in names
        assert "db-01" in names

    def test_resource_centric_format(self, tmp_path: Path, config_dir: Path) -> None:
        """Extracts names from resource-centric format."""
        pkg = _create_package(
            config_dir / "envs",
            "prod",
            "test-pkg",
            provider_subdir="proxmox",
            resources=["resources.yaml"],
        )
        data = {
            "resources": [
                {"name": "web-01", "type": "vm", "provider": "proxmox"},
                {"name": "db-01", "type": "vm", "provider": "proxmox"},
            ]
        }
        (pkg / "resources.yaml").write_text(yaml.dump(data))

        mover = PackageMover(config_dir=config_dir, generated_dir=tmp_path)
        manifest = mover._parse_manifest(pkg / "infrafoundry.yml")
        names = mover._extract_resource_names(pkg, manifest)
        assert "web-01" in names
        assert "db-01" in names


class TestExecuteRollback:
    """Tests for PackageMover.execute rollback behaviour."""

    def test_rollback_on_state_db_failure_preserves_source(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """On state DB failure, source directory is preserved and target is cleaned up."""
        pkg = _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        # Make _update_state_db raise
        with (
            patch.object(mover, "_update_state_db", side_effect=RuntimeError("DB connection lost")),
            pytest.raises(RuntimeError, match="DB connection lost"),
        ):
            mover.execute("prod", "my-cluster", "staging")

        # Source should still exist (rollback restored it from target copy)
        assert pkg.exists()
        # Target should be cleaned up
        assert not (config_dir / "envs" / "staging" / "my-cluster").exists()

    def test_rollback_on_terraform_state_mv_failure(
        self, config_dir: Path, generated_dir: Path
    ) -> None:
        """When terraform state mv fails, config and both states are left as they were."""
        mover, fake, pkg, source_tf, target_tf = _local_setup(
            config_dir, generated_dir, ["web_01", "db_01"], ["other"]
        )
        fake.runner.state_mv_files.side_effect = RuntimeError("state mv exploded")
        source_before = (source_tf / "terraform.tfstate").read_bytes()
        target_before = (target_tf / "terraform.tfstate").read_bytes()

        with pytest.raises(RuntimeError, match="state mv exploded"):
            mover.execute("prod", "my-cluster", "staging")

        assert pkg.exists()
        assert not (config_dir / "envs" / "staging" / "my-cluster").exists()
        assert (source_tf / "terraform.tfstate").read_bytes() == source_before
        assert (target_tf / "terraform.tfstate").read_bytes() == target_before

    def test_rollback_after_state_move_restores_both_states(
        self, config_dir: Path, generated_dir: Path
    ) -> None:
        """A failure after the states were written puts both back byte for byte."""
        mover, _, pkg, source_tf, target_tf = _local_setup(
            config_dir, generated_dir, ["web_01", "db_01"], ["other"]
        )
        source_before = (source_tf / "terraform.tfstate").read_bytes()
        target_before = (target_tf / "terraform.tfstate").read_bytes()

        with (
            patch.object(mover, "_update_state_db", side_effect=RuntimeError("DB connection lost")),
            pytest.raises(RuntimeError, match="DB connection lost"),
        ):
            mover.execute("prod", "my-cluster", "staging")

        assert (source_tf / "terraform.tfstate").read_bytes() == source_before
        assert (target_tf / "terraform.tfstate").read_bytes() == target_before
        assert not (source_tf / "terraform.tfstate.backup").exists()
        assert not (target_tf / "terraform.tfstate.backup").exists()
        assert pkg.exists()

    def test_address_in_target_stops_before_any_change(
        self, config_dir: Path, generated_dir: Path
    ) -> None:
        """An address the target holds raises a clear error and changes nothing."""
        mover, fake, pkg, _, _ = _local_setup(
            config_dir, generated_dir, ["web_01", "db_01"], ["web_01"]
        )

        with pytest.raises(ConfigurationError, match=r"terraform_data\.web_01.*already exists"):
            mover.execute("prod", "my-cluster", "staging")

        fake.runner.state_mv_files.assert_not_called()
        assert pkg.exists()
        assert not (config_dir / "envs" / "staging" / "my-cluster").exists()

    def test_rollback_error_raises_package_move_rollback_error(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """PackageMoveRollbackError raised when undo also fails."""
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        # Make _update_state_db raise to trigger rollback
        with patch.object(mover, "_update_state_db", side_effect=RuntimeError("DB fail")):
            # Make shutil.rmtree fail during rollback (target cleanup)
            original_rmtree = shutil.rmtree

            def rmtree_that_fails_on_target(path: Any, *args: Any, **kwargs: Any) -> Any:
                if "staging" in str(path) and "my-cluster" in str(path):
                    raise OSError("Cannot remove target during rollback")
                return original_rmtree(path, *args, **kwargs)

            with patch(
                "infrafoundry.core.package_mover.shutil.rmtree",
                side_effect=rmtree_that_fails_on_target,
            ):
                with pytest.raises(PackageMoveRollbackError) as exc_info:
                    mover.execute("prod", "my-cluster", "staging")

                assert exc_info.value.original_error is not None
                assert len(exc_info.value.rollback_errors) > 0

    def test_happy_path_unchanged(
        self, mover: PackageMover, config_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """Happy path still works with rollback machinery in place."""
        pkg = _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        with patch.object(mover, "_update_state_db", return_value=True):
            result = mover.execute("prod", "my-cluster", "staging")

        assert result["dry_run"] is False
        assert not pkg.exists()
        assert (config_dir / "envs" / "staging" / "my-cluster" / "infrafoundry.yml").exists()

    def test_state_manager_injection(
        self, config_dir: Path, generated_dir: Path, mock_terraform_runner: MagicMock
    ) -> None:
        """state_manager kwarg is used instead of creating a default."""
        mock_state_mgr = MagicMock()
        mock_state_mgr.get_resources.return_value = []
        mover = PackageMover(
            config_dir=config_dir,
            generated_dir=generated_dir,
            terraform_runner=mock_terraform_runner,
            state_manager=mock_state_mgr,
        )
        _create_package(config_dir / "envs", "prod", "my-cluster", provider_subdir="proxmox")
        (config_dir / "envs" / "staging").mkdir(parents=True)
        mock_terraform_runner.state_list.return_value = []

        mover.execute("prod", "my-cluster", "staging")

        mock_state_mgr.initialize.assert_called()
        mock_state_mgr.get_resources.assert_called_once()


class TestUpdateStateDbScope:
    """_update_state_db moves only the moved package's resources (#1139)."""

    @pytest.fixture
    def state_mgr(self, tmp_path: Path) -> Any:
        from infrafoundry.core.state.state_manager import StateManager

        mgr = StateManager(connection_string=f"sqlite:///{tmp_path / 'isolated-state.db'}")
        mgr.initialize()
        return mgr

    @pytest.fixture
    def db_mover(
        self,
        config_dir: Path,
        generated_dir: Path,
        state_mgr: Any,
        mock_terraform_runner: MagicMock,
    ) -> PackageMover:
        return PackageMover(
            config_dir=config_dir,
            generated_dir=generated_dir,
            terraform_runner=mock_terraform_runner,
            state_manager=state_mgr,
        )

    @staticmethod
    def _track(state_mgr: Any, env: str, provider: str, name: str) -> None:
        from infrafoundry.core.state.models import ResourceState

        dep = state_mgr.create_deployment(environment=env, command="apply")
        state_mgr.track_resource(
            deployment_id=dep,
            environment=env,
            provider=provider,
            resource_type="vm",
            name=name,
            state=ResourceState.ACTIVE,
        )

    @staticmethod
    def _names(state_mgr: Any, env: str) -> set[str]:
        return {r.name for r in state_mgr.get_resources(environment=env)}

    def test_only_moved_package_rows_move(self, db_mover: PackageMover, state_mgr: Any) -> None:
        for name in ("pkg-a-vm", "pkg-b-vm"):
            self._track(state_mgr, "prod", "proxmox", name)

        moved = db_mover._update_state_db(
            "prod", "staging", "proxmox", "pkg-a", resource_names=["pkg-a-vm"]
        )

        assert moved is True
        assert self._names(state_mgr, "staging") == {"pkg-a-vm"}
        assert self._names(state_mgr, "prod") == {"pkg-b-vm"}

    def test_rollback_direction_restores_only_same_rows(
        self, db_mover: PackageMover, state_mgr: Any
    ) -> None:
        for name in ("pkg-a-vm", "pkg-b-vm"):
            self._track(state_mgr, "prod", "proxmox", name)
        self._track(state_mgr, "staging", "proxmox", "pre-existing")

        db_mover._update_state_db(
            "prod", "staging", "proxmox", "pkg-a", resource_names=["pkg-a-vm"]
        )
        db_mover._update_state_db(
            "staging", "prod", "proxmox", "pkg-a", resource_names=["pkg-a-vm"]
        )

        assert self._names(state_mgr, "prod") == {"pkg-a-vm", "pkg-b-vm"}
        assert self._names(state_mgr, "staging") == {"pre-existing"}

    def test_empty_names_moves_nothing(self, db_mover: PackageMover, state_mgr: Any) -> None:
        self._track(state_mgr, "prod", "proxmox", "pkg-a-vm")

        assert db_mover._update_state_db("prod", "staging", "proxmox", "pkg-a") is False
        assert (
            db_mover._update_state_db("prod", "staging", "proxmox", "pkg-a", resource_names=[])
            is False
        )
        assert self._names(state_mgr, "prod") == {"pkg-a-vm"}
        assert self._names(state_mgr, "staging") == set()

    def test_spans_listed_providers_only(self, db_mover: PackageMover, state_mgr: Any) -> None:
        self._track(state_mgr, "prod", "proxmox", "pkg-a-vm")
        self._track(state_mgr, "prod", "netapp", "pkg-a-vm")
        self._track(state_mgr, "prod", "other", "pkg-a-vm")

        db_mover._update_state_db(
            "prod",
            "staging",
            "proxmox",
            "pkg-a",
            resource_names=["pkg-a-vm"],
            providers=["proxmox", "netapp"],
        )

        remaining = state_mgr.get_resources(environment="prod")
        assert [r.provider for r in remaining] == ["other"]
