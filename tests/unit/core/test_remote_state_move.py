"""Unit tests for moving Terraform state addresses between state endpoints (#1862)."""

import json
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.config.backend_config import BackendConfig
from infrafoundry.core.exceptions import ConfigurationError, TerraformError
from infrafoundry.core.remote_state_move import (
    OrchestratorTargetBackend,
    RemoteStateMover,
    StateEndpoint,
    scaffold_snapshot,
)
from tests.helpers.fake_state_runner import FakeStateRunner, resource_names, state_doc

ADDRESS = "terraform_data.web_01"


def _undo_all(stack: list[Callable[[], None]]) -> None:
    for undo in reversed(stack):
        undo()


@pytest.fixture
def dirs(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "prod" / "terraform" / "fw-test"
    target = tmp_path / "stage" / "terraform" / "fw-test"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    return source, target


class TestRemoteToRemote:
    """Both states live in a backend."""

    def _setup(self, dirs: tuple[Path, Path]) -> tuple[FakeStateRunner, RemoteStateMover, Any]:
        source, target = dirs
        fake = FakeStateRunner(
            {
                source: state_doc(["web_01", "db_01"], serial=4, lineage="src"),
                target: state_doc(["other"], serial=2, lineage="tgt"),
            }
        )
        mover = RemoteStateMover(fake.runner)
        prepared = mover.prepare(
            StateEndpoint("prod", "fw-test", source, True),
            StateEndpoint("stage", "fw-test", target, True),
            [ADDRESS],
        )
        return fake, mover, prepared

    def test_prepare_pushes_nothing(self, dirs: tuple[Path, Path]) -> None:
        fake, _, prepared = self._setup(dirs)
        assert fake.pushes == []
        assert resource_names(prepared.target_new.decode()) == ["other", "web_01"]
        assert resource_names(prepared.source_new.decode()) == ["db_01"]

    def test_commit_pushes_target_then_source(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake, mover, prepared = self._setup(dirs)
        stack: list[Callable[[], None]] = []
        mover.commit_target(prepared, stack)
        mover.commit_source(prepared, stack)
        assert [d for d, _ in fake.pushes] == [target, source]
        assert resource_names(fake.backends[target]) == ["other", "web_01"]
        assert resource_names(fake.backends[source]) == ["db_01"]
        assert len(stack) == 2

    def test_rollback_restores_both_with_newer_serial(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake, mover, prepared = self._setup(dirs)
        stack: list[Callable[[], None]] = []
        mover.commit_target(prepared, stack)
        mover.commit_source(prepared, stack)
        pushed_serials = {d: json.loads(fake.backends[d])["serial"] for d in (source, target)}
        _undo_all(stack)
        assert resource_names(fake.backends[source]) == ["db_01", "web_01"]
        assert resource_names(fake.backends[target]) == ["other"]
        for directory in (source, target):
            restored = json.loads(fake.backends[directory])
            assert restored["serial"] == pushed_serials[directory] + 1
        assert json.loads(fake.backends[source])["lineage"] == "src"

    def test_failed_source_push_leaves_target_to_roll_back(self, dirs: tuple[Path, Path]) -> None:
        _, target = dirs
        fake, mover, prepared = self._setup(dirs)
        fake.fail_push_at = 1
        stack: list[Callable[[], None]] = []
        mover.commit_target(prepared, stack)
        with pytest.raises(TerraformError, match="push refused"):
            mover.commit_source(prepared, stack)
        _undo_all(stack)
        assert resource_names(fake.backends[target]) == ["other"]

    def test_state_changed_since_read_aborts_before_push(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake, mover, prepared = self._setup(dirs)
        fake.backends[target] = state_doc(["other"], serial=3, lineage="tgt")
        with pytest.raises(TerraformError, match="changed while the move was prepared"):
            mover.commit_target(prepared, [])
        assert fake.pushes == []
        assert resource_names(fake.backends[source]) == ["db_01", "web_01"]

    def test_lineage_change_aborts(self, dirs: tuple[Path, Path]) -> None:
        _, target = dirs
        fake, mover, prepared = self._setup(dirs)
        fake.backends[target] = state_doc(["other"], serial=2, lineage="someone-else")
        with pytest.raises(TerraformError, match="changed while the move"):
            mover.commit_target(prepared, [])

    def test_verification_mismatch_registers_undo(self, dirs: tuple[Path, Path]) -> None:
        _, target = dirs
        fake, mover, prepared = self._setup(dirs)
        fake.corrupt_after_push = True
        stack: list[Callable[[], None]] = []
        with pytest.raises(TerraformError, match="differs from the state pushed"):
            mover.commit_target(prepared, stack)
        assert len(stack) == 1
        fake.corrupt_after_push = False
        _undo_all(stack)
        assert resource_names(fake.backends[target]) == ["other"]


class TestOtherCombinations:
    """Local and empty endpoints."""

    def test_local_source_to_empty_remote_target(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        (source / "terraform.tfstate").write_text(state_doc(["web_01", "db_01"], lineage="src"))
        fake = FakeStateRunner({target: ""})
        mover = RemoteStateMover(fake.runner)
        prepared = mover.prepare(
            StateEndpoint("prod", "fw-test", source, False),
            StateEndpoint("stage", "fw-test", target, True),
            [ADDRESS],
        )
        stack: list[Callable[[], None]] = []
        mover.commit_target(prepared, stack)
        mover.commit_source(prepared, stack)
        assert resource_names(fake.backends[target]) == ["web_01"]
        assert resource_names((source / "terraform.tfstate").read_text()) == ["db_01"]
        _undo_all(stack)
        assert resource_names((source / "terraform.tfstate").read_text()) == ["db_01", "web_01"]
        # an empty target is emptied again, not deleted
        assert resource_names(fake.backends[target]) == []

    def test_remote_source_to_local_target_without_state(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake = FakeStateRunner({source: state_doc(["web_01"], serial=3, lineage="src")})
        mover = RemoteStateMover(fake.runner)
        prepared = mover.prepare(
            StateEndpoint("prod", "fw-test", source, True),
            StateEndpoint("stage", "fw-test", target, False),
            [ADDRESS],
        )
        stack: list[Callable[[], None]] = []
        mover.commit_target(prepared, stack)
        mover.commit_source(prepared, stack)
        assert resource_names((target / "terraform.tfstate").read_text()) == ["web_01"]
        assert resource_names(fake.backends[source]) == []
        _undo_all(stack)
        assert not (target / "terraform.tfstate").exists()
        assert resource_names(fake.backends[source]) == ["web_01"]

    def test_local_target_state_is_restored(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        original = state_doc(["other"], lineage="tgt")
        (target / "terraform.tfstate").write_text(original)
        fake = FakeStateRunner({source: state_doc(["web_01"], lineage="src")})
        mover = RemoteStateMover(fake.runner)
        prepared = mover.prepare(
            StateEndpoint("prod", "fw-test", source, True),
            StateEndpoint("stage", "fw-test", target, False),
            [ADDRESS],
        )
        stack: list[Callable[[], None]] = []
        mover.commit_target(prepared, stack)
        assert resource_names((target / "terraform.tfstate").read_text()) == ["other", "web_01"]
        _undo_all(stack)
        assert (target / "terraform.tfstate").read_text() == original

    def test_mv_failure_pushes_nothing(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake = FakeStateRunner({source: state_doc(["web_01"]), target: state_doc([])})
        fake.runner.state_mv_files.side_effect = TerraformError("state mv failed")
        mover = RemoteStateMover(fake.runner)
        with pytest.raises(TerraformError, match="state mv failed"):
            mover.prepare(
                StateEndpoint("prod", "fw-test", source, True),
                StateEndpoint("stage", "fw-test", target, True),
                [ADDRESS],
            )
        assert fake.pushes == []

    def test_init_failure_is_reported(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake = FakeStateRunner({source: state_doc(["web_01"]), target: ""})
        fake.runner.initialize.return_value = {"success": False, "error": "no credentials"}
        with pytest.raises(TerraformError, match="no credentials"):
            RemoteStateMover(fake.runner).prepare(
                StateEndpoint("prod", "fw-test", source, True),
                StateEndpoint("stage", "fw-test", target, True),
                [ADDRESS],
            )

    def test_mv_that_moves_nothing_is_rejected(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake = FakeStateRunner({source: state_doc(["web_01"]), target: ""})
        fake.runner.state_mv_files.side_effect = None
        with pytest.raises(TerraformError, match="did not put 1 address"):
            RemoteStateMover(fake.runner).prepare(
                StateEndpoint("prod", "fw-test", source, True),
                StateEndpoint("stage", "fw-test", target, True),
                [ADDRESS],
            )


class TestPushScratchDirectory:
    """The scratch directory a push uses holds state, so only its owner may enter it."""

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits")
    def test_push_directory_is_private(self, dirs: tuple[Path, Path]) -> None:
        source, target = dirs
        fake = FakeStateRunner(
            {source: state_doc(["web_01"], lineage="src"), target: state_doc([], lineage="tgt")}
        )
        modes: list[int] = []
        original = fake.runner.state_push.side_effect

        def _spy(directory: Path, state_file: Path) -> None:
            modes.append(stat.S_IMODE(state_file.parent.stat().st_mode))
            original(directory, state_file)

        fake.runner.state_push.side_effect = _spy
        mover = RemoteStateMover(fake.runner)
        previous = os.umask(0)
        try:
            prepared = mover.prepare(
                StateEndpoint("prod", "fw-test", source, True),
                StateEndpoint("stage", "fw-test", target, True),
                [ADDRESS],
            )
            mover.commit_target(prepared, [])
        finally:
            os.umask(previous)
        assert modes == [0o700]


class TestScaffoldSnapshot:
    """Undoing the files init and rendering add to a target directory."""

    def test_removes_new_files_and_created_directory(self, tmp_path: Path) -> None:
        directory = tmp_path / "terraform" / "fw-test"
        undo = scaffold_snapshot(directory)
        directory.mkdir(parents=True)
        (directory / "backend.tf").write_text("x")
        (directory / ".terraform").mkdir()
        (directory / ".terraform.lock.hcl").write_text("x")
        undo()
        assert not directory.exists()

    def test_keeps_files_that_existed(self, tmp_path: Path) -> None:
        directory = tmp_path / "fw-test"
        directory.mkdir()
        (directory / "backend.tf").write_text("old")
        undo = scaffold_snapshot(directory)
        (directory / ".terraform").mkdir()
        undo()
        assert (directory / "backend.tf").read_text() == "old"
        assert not (directory / ".terraform").exists()


def _s3_backend() -> BackendConfig:
    return BackendConfig(
        type="s3",  # type: ignore[arg-type]
        s3={"bucket": "example-tfstate", "key": "infra/stage/terraform.tfstate", "region": "r"},  # type: ignore[arg-type]
    )


class TestOrchestratorTargetBackend:
    """Location and rendering come from the environment settings and the peer set."""

    def _adapter(
        self, backend: Any, peers: dict[str, Any], directory: Path | None = None
    ) -> tuple[OrchestratorTargetBackend, MagicMock]:
        config_manager = MagicMock()
        config_manager.load_environment.return_value.backend = backend
        orchestrator = MagicMock()
        orchestrator.backend_providers.return_value = peers
        factory = MagicMock(return_value=orchestrator)
        return OrchestratorTargetBackend(config_manager, factory), factory

    def test_local_backend_describes_none_without_building_orchestrator(self) -> None:
        adapter, factory = self._adapter(BackendConfig(), {})
        assert adapter.describe("stage", "fw-test") is None
        factory.assert_not_called()

    def test_missing_settings_describes_none(self) -> None:
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError
        factory = MagicMock()
        adapter = OrchestratorTargetBackend(config_manager, factory)
        assert adapter.describe("stage", "fw-test") is None
        factory.assert_not_called()

    def test_single_peer_keeps_configured_key(self) -> None:
        adapter, _ = self._adapter(_s3_backend(), {"fw-test": MagicMock()})
        assert adapter.describe("stage", "fw-test") == "s3:infra/stage/terraform.tfstate"

    def test_two_peers_derive_a_key_per_provider(self) -> None:
        peers = {"fw-test": MagicMock(), "dns": MagicMock()}
        adapter, _ = self._adapter(_s3_backend(), peers)
        assert adapter.describe("stage", "dns") == "s3:infra/stage/dns/terraform.tfstate"

    def test_unresolvable_peers_fall_back_to_the_provider_alone(self) -> None:
        adapter, factory = self._adapter(_s3_backend(), {})
        factory.return_value.backend_providers.side_effect = RuntimeError("boom")
        assert adapter.describe("stage", "fw-test") == "s3:infra/stage/terraform.tfstate"

    def test_render_writes_through_the_provider(self, tmp_path: Path) -> None:
        provider = MagicMock()
        provider.terraform_dir = tmp_path / "stage" / "terraform" / "fw-test"
        provider.render_backend.return_value = True
        adapter, factory = self._adapter(_s3_backend(), {"fw-test": provider})
        assert adapter.render("stage", "fw-test", provider.terraform_dir) is True
        provider.render_backend.assert_called_once_with()
        assert provider.terraform_dir.is_dir()
        adapter.render("stage", "fw-test", provider.terraform_dir)
        factory.assert_called_once()

    def test_render_unknown_provider(self, tmp_path: Path) -> None:
        adapter, _ = self._adapter(_s3_backend(), {})
        with pytest.raises(ConfigurationError, match="no resources in environment"):
            adapter.render("stage", "fw-test", tmp_path)

    def test_render_mismatched_directory(self, tmp_path: Path) -> None:
        provider = MagicMock()
        provider.terraform_dir = tmp_path / "elsewhere"
        adapter, _ = self._adapter(_s3_backend(), {"fw-test": provider})
        with pytest.raises(ConfigurationError, match="not "):
            adapter.render("stage", "fw-test", tmp_path / "expected")
        provider.render_backend.assert_not_called()
