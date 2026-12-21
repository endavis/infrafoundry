"""Tests for the approved-plan guarantee (#2083)."""

from __future__ import annotations

import dataclasses
import enum
import ipaddress
import stat
import sys
from pathlib import Path, PurePosixPath
from typing import Any

import click
import pytest

from infrafoundry.core.approved_plan import ApprovedRun, plan_fingerprint

KEY = b"k" * 32


@dataclasses.dataclass(frozen=True)
class _Live:
    name: str
    raw: dict[str, Any]


@dataclasses.dataclass(frozen=True)
class _Diff:
    adds: list[_Live]
    note: str = ""


class _Color(enum.Enum):
    RED = "red"


class TestFingerprint:
    def test_same_input_and_key_match(self) -> None:
        a = plan_fingerprint(KEY, {"x": [1, 2], "y": "z"})
        assert a == plan_fingerprint(KEY, {"y": "z", "x": [1, 2]})

    def test_changed_value_or_key_differs(self) -> None:
        base = plan_fingerprint(KEY, {"x": 1})
        assert base != plan_fingerprint(KEY, {"x": 2})
        assert base != plan_fingerprint(b"o" * 32, {"x": 1})

    def test_changed_secret_changes_it_and_value_is_not_in_it(self) -> None:
        a = plan_fingerprint(KEY, {"auth": "example-secret-one"})
        b = plan_fingerprint(KEY, {"auth": "example-secret-two"})
        assert a != b
        assert "example-secret" not in a

    def test_raw_field_is_ignored(self) -> None:
        one = _Diff([_Live("a", {"counter": 1})])
        two = _Diff([_Live("a", {"counter": 2})])
        assert plan_fingerprint(KEY, one) == plan_fingerprint(KEY, two)
        assert plan_fingerprint(KEY, one) != plan_fingerprint(KEY, _Diff([_Live("b", {})]))

    def test_sets_are_order_free_and_lists_are_not(self) -> None:
        assert plan_fingerprint(KEY, {3, 1, 2}) == plan_fingerprint(KEY, {1, 2, 3})
        assert plan_fingerprint(KEY, [1, 2]) != plan_fingerprint(KEY, [2, 1])

    def test_supported_types(self) -> None:
        material = [
            None,
            True,
            1.5,
            _Color.RED,
            b"\x00\x01",
            PurePosixPath("/a/b"),
            ipaddress.ip_address("192.0.2.1"),
            ipaddress.ip_network("198.51.100.0/24"),
            frozenset({"a"}),
        ]
        assert len(plan_fingerprint(KEY, material)) == 64

    def test_unsupported_type_raises_without_the_value(self) -> None:
        with pytest.raises(TypeError, match="object") as err:
            plan_fingerprint(KEY, [object()])
        assert "0x" not in str(err.value)

    def test_bool_and_int_differ_from_string(self) -> None:
        assert plan_fingerprint(KEY, 1) != plan_fingerprint(KEY, "1")


def _run(tmp_path: Path, approve: Any = None) -> ApprovedRun:
    return ApprovedRun(approve or (lambda: True), tmp_path / "env" / ".approved-plan", KEY)


class TestApprovedRun:
    def test_repr_hides_key(self, tmp_path: Path) -> None:
        assert KEY.decode() not in repr(_run(tmp_path))

    def test_nothing_is_written_until_a_plan_file_is_asked_for(self, tmp_path: Path) -> None:
        run = _run(tmp_path)
        assert run.plan_options("p", "direct", saves_plan=False) == {"plan_key": KEY}
        assert not (tmp_path / "env").exists()

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits")
    def test_plan_file_is_private(self, tmp_path: Path) -> None:
        run = _run(tmp_path)
        options = run.plan_options("p/../x", "terraform", saves_plan=True)
        out = Path(options["plan_out"])
        assert out.parent == run.plan_dir
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
        assert stat.S_IMODE(run.plan_dir.stat().st_mode) == 0o700
        assert (run.plan_dir / ".gitignore").read_text() == "*\n"
        # a second call keeps the same file
        assert run.plan_options("p/../x", "terraform", saves_plan=True)["plan_out"] == str(out)

    def test_remember_keeps_only_fingerprinted_results(self, tmp_path: Path) -> None:
        run = _run(tmp_path)
        run.remember("p", "t", {"success": True})
        assert run.remembered("p") == {}
        run.remember("p", "t", {"fingerprint": "abc", "plan_file": "/x", "skipped": True})
        plan = run.remembered("p")["t"]
        assert (plan.fingerprint, plan.plan_file, plan.skipped) == ("abc", "/x", True)

    def test_ask_treats_an_exception_as_a_no_and_keeps_it(self, tmp_path: Path) -> None:
        def boom() -> bool:
            raise click.Abort

        run = _run(tmp_path, boom)
        assert run.ask() is False
        assert isinstance(run.declined_by, click.Abort)
        assert _run(tmp_path, lambda: False).ask() is False
        assert _run(tmp_path, lambda: True).ask() is True

    def test_cleanup_removes_only_its_directory(self, tmp_path: Path) -> None:
        neighbour = tmp_path / "env" / "terraform" / "p"
        neighbour.mkdir(parents=True)
        (neighbour / "main.tf").write_text("x")
        run = _run(tmp_path)
        run.plan_options("p", "terraform", saves_plan=True)
        run.cleanup()
        run.cleanup()
        assert not run.plan_dir.exists()
        assert (neighbour / "main.tf").read_text() == "x"
        assert (tmp_path / "env").is_dir()

    def test_cleanup_without_use_touches_nothing(self, tmp_path: Path) -> None:
        run = _run(tmp_path)
        run.plan_dir.mkdir(parents=True)
        run.cleanup()  # never created by this object
        assert run.plan_dir.exists()

    def test_begin_removes_a_leftover(self, tmp_path: Path) -> None:
        run = _run(tmp_path)
        run.plan_dir.mkdir(parents=True)
        (run.plan_dir / "old.tfplan").write_text("x")
        run.begin()
        assert not run.plan_dir.exists()

    def test_begin_leaves_a_directory_it_did_not_write(self, tmp_path: Path) -> None:
        run = _run(tmp_path)
        run.plan_dir.mkdir(parents=True)
        (run.plan_dir / "notes.txt").write_text("keep")
        run.begin()
        assert (run.plan_dir / "notes.txt").read_text() == "keep"
        with pytest.raises(OSError):
            run.plan_options("p", "terraform", saves_plan=True)
        run.cleanup()  # never created by this object
        assert (run.plan_dir / "notes.txt").read_text() == "keep"

    @pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
    def test_a_symlink_is_removed_not_followed(self, tmp_path: Path) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        run = _run(tmp_path)
        run.plan_dir.parent.mkdir(parents=True)
        run.plan_dir.symlink_to(outside, target_is_directory=True)
        run.begin()
        assert not run.plan_dir.exists() and not run.plan_dir.is_symlink()
        assert (outside / "keep.txt").read_text() == "keep"
        run.plan_options("p", "terraform", saves_plan=True)
        run.cleanup()
        assert (outside / "keep.txt").read_text() == "keep"

    @pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
    def test_a_link_inside_the_directory_is_not_followed(self, tmp_path: Path) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        run = _run(tmp_path)
        run.plan_options("p", "terraform", saves_plan=True)
        (run.plan_dir / "link").symlink_to(outside, target_is_directory=True)
        run.cleanup()
        assert not run.plan_dir.exists()
        assert (outside / "keep.txt").read_text() == "keep"


class TestConfigDigest:
    @pytest.fixture
    def manager(self, tmp_path: Path) -> Any:
        from infrafoundry.core.config import ConfigManager

        envs = tmp_path / "envs"
        (envs / "dev" / "resources").mkdir(parents=True)
        (envs / "other" / "resources").mkdir(parents=True)
        (envs / "dev" / "settings.yaml").write_text("a: 1\n")
        (envs / "dev" / "resources" / "vm.yaml").write_text("name: vm\n")
        (envs / "other" / "resources" / "vm.yaml").write_text("name: other\n")
        return ConfigManager(envs)

    def _digest(self, manager: Any) -> str:
        return str(manager.config_digest("dev", KEY))

    def test_same_files_same_digest_and_the_key_matters(self, manager: Any) -> None:
        assert self._digest(manager) == self._digest(manager)
        assert self._digest(manager) != manager.config_digest("dev", b"o" * 32)

    def test_an_edit_changes_it(self, manager: Any) -> None:
        before = self._digest(manager)
        (manager.base_dir / "dev" / "resources" / "vm.yaml").write_text("name: vm2\n")
        assert self._digest(manager) != before

    def test_an_added_and_a_removed_file_change_it(self, manager: Any) -> None:
        before = self._digest(manager)
        added = manager.base_dir / "dev" / "resources" / "new.yaml"
        added.write_text("name: new\n")
        with_new = self._digest(manager)
        assert with_new != before
        added.unlink()
        assert self._digest(manager) == before
        (manager.base_dir / "dev" / "settings.yaml").unlink()
        assert self._digest(manager) != before

    def test_a_top_level_file_of_envs_counts(self, manager: Any) -> None:
        before = self._digest(manager)
        (manager.base_dir / "shared.yaml").write_text("x: 1\n")
        assert self._digest(manager) != before

    def test_swap_backup_lock_and_other_environments_do_not(self, manager: Any) -> None:
        before = self._digest(manager)
        resources = manager.base_dir / "dev" / "resources"
        (resources / ".vm.yaml.swp").write_text("x")
        (resources / "vm.yaml~").write_text("x")
        (resources / "#vm.yaml#").write_text("x")
        (resources / ".#vm.yaml").write_text("x")
        (resources / "__pycache__").mkdir()
        (resources / "__pycache__" / "a.pyc").write_text("x")
        (manager.base_dir / "other" / "resources" / "vm.yaml").write_text("name: changed\n")
        assert self._digest(manager) == before

    def test_a_rewrite_with_the_same_content_is_not_a_change(self, manager: Any) -> None:
        before = self._digest(manager)
        path = manager.base_dir / "dev" / "resources" / "vm.yaml"
        path.write_text(path.read_text())
        assert self._digest(manager) == before

    def test_sops_config_counts_though_it_is_a_dotfile(self, manager: Any) -> None:
        before = self._digest(manager)
        (manager.base_dir / ".sops.yaml").write_text("creation_rules: []\n")
        assert self._digest(manager) != before
