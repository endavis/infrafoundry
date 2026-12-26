"""Tests for the ``system.watchdog`` manager (#2123). The service layer is faked; no SSH."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.plan_details import ResourceChange
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.components import system_watchdog as comp
from infrafoundry.providers.opnsense.components.system_watchdog import SystemWatchdogManager
from infrafoundry.providers.opnsense.services import system_watchdog as svc

SVC = "infrafoundry.providers.opnsense.components.system_watchdog.svc"
CFG = svc.WatchdogConfig()


def _resource(**config: Any) -> list[ResourceConfig]:
    return [
        ResourceConfig(
            name="system.watchdog", type="system.watchdog", provider="opnsense", config=config
        )
    ]


def _managed() -> list[ResourceConfig]:
    return _resource()


def _clean() -> svc.WatchdogState:
    return svc.WatchdogState(0, svc.FileState(), svc.FileState(), svc.FileState(), ())


def _in_sync(config: svc.WatchdogConfig = CFG) -> svc.WatchdogState:
    return svc.WatchdogState(
        uid=0,
        check=svc.FileState("file", 0o755, 0, 0, svc.render_check_script()),
        rc=svc.FileState("file", 0o644, 0, 0, svc.render_rc_conf(config)),
        probe=svc.FileState(),
        processes=(svc.watchdog_flags(config),),
    )


@pytest.fixture
def fake(tmp_path: Path) -> Any:
    """A manager with the service layer patched; ``fake.states`` feeds ``read_state``."""
    with patch(SVC) as service:
        # Keep the pure helpers real; fake only what touches the firewall.
        for name in (
            "WatchdogConfig",
            "drift",
            "install_warnings",
            "kept_warnings",
            "unmarked_paths",
            "FileState",
        ):
            setattr(service, name, getattr(svc, name))
        service.read_state.return_value = _clean()
        service.remove.return_value = svc.RemoveResult((svc.RC_PATH,), (), True)
        service.resolve_target.return_value = "target"
        manager = SystemWatchdogManager(tmp_path)
        manager.svc = service  # type: ignore[attr-defined]
        yield manager


class TestPlan:
    def test_clean_firewall_is_one_update_showing_the_settings(self, fake: Any) -> None:
        diff = fake.plan("env", _resource(enabled=True))
        assert len(diff.updates) == 1
        assert not diff.is_empty
        changes = diff.describe_changes("system.watchdog")
        assert [c.action for c in changes] == ["update"]
        assert {f.name for f in changes[0].fields} >= {"enabled", "timeout", "interval"}

    def test_in_sync_is_empty(self, fake: Any) -> None:
        fake.svc.read_state.return_value = _in_sync()
        assert fake.plan("env", _resource()).is_empty

    def test_changed_timeout_shows_old_and_new(self, fake: Any) -> None:
        fake.svc.read_state.return_value = _in_sync()
        diff = fake.plan("env", _resource(timeout=240))
        (change,) = diff.describe_changes("system.watchdog")
        timeout = next(f for f in change.fields if f.name == "timeout")
        assert (timeout.old, timeout.new) == ("120", "240")

    def test_unmarked_rc_file_warns(self, fake: Any) -> None:
        unmarked = svc.FileState("file", 0o644, 0, 0, "watchdogd_enable=YES\n")
        fake.svc.read_state.return_value = svc.WatchdogState(
            0, svc.FileState(), unmarked, svc.FileState(), ()
        )
        diff = fake.plan("env", _resource())
        assert any("replaced" in w for w in diff.warnings)

    def test_disabled_and_installed_is_an_update(self, fake: Any) -> None:
        fake.svc.read_state.return_value = _in_sync()
        assert len(fake.plan("env", _resource(enabled=False)).updates) == 1

    def test_disabled_and_not_installed_is_empty(self, fake: Any) -> None:
        assert fake.plan("env", _resource(enabled=False)).is_empty

    def test_block_removed_with_a_managed_row_is_one_delete(self, fake: Any) -> None:
        fake.svc.read_state.return_value = _in_sync()
        diff = fake.plan("env", [], managed_resources=_managed())
        assert len(diff.deletes) == 1
        assert not diff.is_empty
        assert [c.action for c in diff.describe_changes("system.watchdog")] == ["delete"]

    def test_block_removed_but_nothing_installed_is_empty(self, fake: Any) -> None:
        assert fake.plan("env", [], managed_resources=_managed()).is_empty

    def test_add_only_removes_nothing_and_never_connects(self, fake: Any) -> None:
        diff = fake.plan("env", [], add_only=True, managed_resources=_managed())
        assert diff.is_empty
        fake.svc.read_state.assert_not_called()

    def test_no_resource_and_no_managed_row_never_connects(self, fake: Any) -> None:
        assert fake.plan("env", [], managed_resources=[]).is_empty
        fake.svc.resolve_target.assert_not_called()

    def test_invalid_config_raises(self, fake: Any) -> None:
        with pytest.raises(InvalidConfigurationError):
            fake.plan("env", _resource(timeout=1))

    def test_ssh_failure_raises(self, fake: Any) -> None:
        fake.svc.read_state.side_effect = RuntimeError("ssh could not connect")
        with pytest.raises(RuntimeError, match="ssh could not connect"):
            fake.plan("env", _resource())

    def test_named_firewall_uses_its_own_ssh_target(self, fake: Any) -> None:
        fake.plan("env", _resource(), provider_name="opnsense@fw-b")
        fake.svc.resolve_target.assert_called_once_with("env", "opnsense@fw-b", fake.config_dir)

    def test_plan_never_prints_file_content(self, fake: Any) -> None:
        diff = fake.plan("env", _resource())
        text = repr(diff.describe_changes("system.watchdog"))
        assert "watchdogd_flags" not in text


class TestApply:
    def test_in_sync_makes_no_write_call(self, fake: Any) -> None:
        fake.svc.read_state.return_value = _in_sync()
        result = fake.apply("env", _resource())
        fake.svc.install.assert_not_called()
        fake.svc.remove.assert_not_called()
        assert result["resources_updated"] == 0

    def test_installs_and_verifies(self, fake: Any) -> None:
        fake.svc.read_state.side_effect = [_clean(), _in_sync()]
        result = fake.apply("env", _resource())
        fake.svc.install.assert_called_once_with("target", CFG)
        assert result["success"] is True
        assert result["resources_updated"] == 1
        assert result["resource_outcomes"][0].action == "update"

    def test_state_mismatch_after_install_raises(self, fake: Any) -> None:
        fake.svc.read_state.side_effect = [_clean(), _clean()]
        with pytest.raises(RuntimeError, match="does not match"):
            fake.apply("env", _resource())

    def test_failing_check_propagates_and_nothing_is_verified(self, fake: Any) -> None:
        fake.svc.install.side_effect = RuntimeError("the check script exited 1")
        with pytest.raises(RuntimeError, match="check script"):
            fake.apply("env", _resource())
        assert fake.svc.read_state.call_count == 1

    def test_disabled_and_installed_removes(self, fake: Any) -> None:
        fake.svc.read_state.return_value = _in_sync()
        result = fake.apply("env", _resource(enabled=False))
        fake.svc.remove.assert_called_once()
        assert result["resources_updated"] == 1

    def test_disabled_and_not_installed_does_nothing(self, fake: Any) -> None:
        result = fake.apply("env", _resource(enabled=False))
        fake.svc.remove.assert_not_called()
        assert result["resources_updated"] == 0

    def test_block_removed_deletes(self, fake: Any) -> None:
        result = fake.apply("env", [], managed_resources=_managed())
        fake.svc.remove.assert_called_once_with("target")
        assert result["resources_deleted"] == 1
        assert result["resource_outcomes"][0].action == "delete"

    def test_block_removed_with_add_only_deletes_nothing(self, fake: Any) -> None:
        result = fake.apply("env", [], add_only=True, managed_resources=_managed())
        fake.svc.remove.assert_not_called()
        assert result["resources_deleted"] == 0

    def test_deletes_only_phase_is_a_no_op(self, fake: Any) -> None:
        fake.apply("env", [], deletes_only=True, managed_resources=_managed())
        fake.svc.resolve_target.assert_not_called()

    def test_unmarked_files_are_kept_with_a_warning(self, fake: Any) -> None:
        fake.svc.remove.return_value = svc.RemoveResult((svc.RC_PATH,), (svc.CHECK_PATH,), True)
        result = fake.apply("env", [], managed_resources=_managed())
        assert any("kept" in w for w in result["warnings"])

    def test_install_over_an_unmarked_file_warns(self, fake: Any) -> None:
        unmarked = svc.FileState("file", 0o644, 0, 0, "watchdogd_enable=YES\n")
        fake.svc.read_state.side_effect = [
            svc.WatchdogState(0, svc.FileState(), unmarked, svc.FileState(), ()),
            _in_sync(),
        ]
        result = fake.apply("env", _resource())
        assert any("replaced" in w for w in result["warnings"])

    def test_named_firewall_uses_its_own_ssh_target(self, fake: Any) -> None:
        fake.apply("env", [], managed_resources=_managed(), provider_name="opnsense@fw-b")
        fake.svc.resolve_target.assert_called_once_with("env", "opnsense@fw-b", fake.config_dir)


class TestDestroy:
    def test_destroy_removes_and_counts(self, fake: Any) -> None:
        result = fake.destroy("env", _resource())
        assert result["resources_destroyed"] == 1

    def test_second_destroy_counts_zero(self, fake: Any) -> None:
        fake.svc.remove.return_value = svc.RemoveResult((), (), False)
        assert fake.destroy("env", _resource())["resources_destroyed"] == 0

    def test_unmarked_files_warn(self, fake: Any) -> None:
        fake.svc.remove.return_value = svc.RemoveResult((), (svc.RC_PATH,), False)
        assert fake.destroy("env", _resource())["warnings"]


class TestMisc:
    def test_delete_scope_and_no_finalization_hook(self) -> None:
        assert SystemWatchdogManager.DELETE_SCOPE == "managed_set"
        assert not hasattr(SystemWatchdogManager, "FINALIZATION_HOOK")

    def test_resource_ids(self, tmp_path: Path) -> None:
        ids = SystemWatchdogManager(tmp_path).get_resource_ids("env", _resource())
        assert ids == {"system.watchdog": "global"}

    def test_diff_repr_lists_only_counts(self) -> None:
        assert "adds=0" in repr(comp.WatchdogDiff({"name": "x"}, delete=True))

    def test_delete_change_object(self) -> None:
        diff = comp.WatchdogDiff(None, delete=True)
        assert diff.describe_changes("system.watchdog") == [
            ResourceChange("delete", "system.watchdog")
        ]
