"""Unit tests for ``HasyncSettingsManager`` (#1389)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.components.hasync_settings import (
    PASSWORD_WRITE_ONLY_WARNING,
    HasyncSettingsManager,
)
from infrafoundry.providers.opnsense.services.hasync_settings import (
    REDACTED,
    HasyncSettingsService,
)

SERVICE_PATH = "infrafoundry.providers.opnsense.components.hasync_settings.HasyncSettingsService"
SECRETS_CM = "infrafoundry.providers.opnsense.components._secrets.ConfigManager"
URI = "secret://env_secrets/opnsense/hasync/password"
FAKE = "FAKE-SYNC-PASSWORD-0001"
OTHER = "FAKE-SYNC-PASSWORD-0002"


def _cm() -> MagicMock:
    env = MagicMock()
    env.secrets = {"opnsense": {"hasync": {"password": FAKE}}}
    cls = MagicMock()
    cls.return_value.load_environment.return_value = env
    return cls


def _live(password: str = "", **over: Any) -> dict[str, Any]:
    live: dict[str, Any] = {
        "disablepreempt": "0",
        "pfsyncinterface": {"": {"selected": 1}, "lan": {"selected": 0}},
        "pfsyncpeerip": "",
        "pfsyncversion": {"1301": {"selected": 0}, "1400": {"selected": 1}},
        "username": "",
        "password": password,
        "syncitems": {"aliases": {"selected": 0}, "rules": {"selected": 0}},
    }
    live.update(over)
    return {"hasync": live}


def _resource(**config: Any) -> ResourceConfig:
    return ResourceConfig(
        name="hasync.settings", type="hasync.settings", provider="opnsense", config=config
    )


def _run(
    method: str, tmp_path: Path, config: dict[str, Any], live: dict[str, Any]
) -> tuple[Any, HasyncSettingsService]:
    service = HasyncSettingsService(MagicMock())
    service.client.request.return_value = live  # type: ignore[attr-defined]
    service.set_settings = MagicMock(return_value={"result": "saved"})  # type: ignore[method-assign]
    service.reconfigure = MagicMock()  # type: ignore[method-assign]
    with patch(SERVICE_PATH) as cls, patch(SECRETS_CM, _cm()):
        cls.from_environment.return_value = service
        result = getattr(HasyncSettingsManager(tmp_path), method)("env", [_resource(**config)])
    return result, service


def _written(service: HasyncSettingsService) -> dict[str, Any]:
    return service.set_settings.call_args.args[0]["hasync"]  # type: ignore[attr-defined,no-any-return]


def test_hook_key() -> None:
    assert HasyncSettingsManager.FINALIZATION_HOOK == "hasync_reconfigure"


def test_in_sync_no_write_and_empty_diff(tmp_path: Path) -> None:
    diff, _ = _run("plan", tmp_path, {"username": ""}, _live())
    assert diff.is_empty
    result, service = _run("apply", tmp_path, {"username": ""}, _live())
    assert result["resource_outcomes"] == []
    service.set_settings.assert_not_called()  # type: ignore[attr-defined]


def test_drift_updates_once_and_plan_is_redacted(tmp_path: Path) -> None:
    config = {"username": "fw-test-sync", "password": URI}
    diff, _ = _run("plan", tmp_path, config, _live(""))
    assert diff.updates == [{"username": "fw-test-sync", "password": REDACTED}]
    assert FAKE not in repr(diff.updates)
    result, service = _run("apply", tmp_path, config, _live(""))
    assert result["resources_updated"] == 1
    service.set_settings.assert_called_once()  # type: ignore[attr-defined]
    service.reconfigure.assert_not_called()  # type: ignore[attr-defined]


def test_unreadable_password_with_other_drift_sends_password(tmp_path: Path) -> None:
    _, service = _run("apply", tmp_path, {"username": "u", "password": URI}, _live(""))
    assert _written(service)["password"] == FAKE


def test_unreadable_password_nothing_else_no_write_and_warns(tmp_path: Path) -> None:
    result, service = _run("apply", tmp_path, {"password": URI}, _live(""))
    service.set_settings.assert_not_called()  # type: ignore[attr-defined]
    assert result["resource_outcomes"] == []
    diff, _ = _run("plan", tmp_path, {"password": URI}, _live(""))
    assert diff.warnings == [PASSWORD_WRITE_ONLY_WARNING]
    assert diff.is_empty


def test_update_password_flag_writes_password(tmp_path: Path) -> None:
    _, service = _run("apply", tmp_path, {"password": URI, "update_password": True}, _live(""))
    assert _written(service)["password"] == FAKE


def test_readable_equal_and_different_password(tmp_path: Path) -> None:
    result, service = _run("apply", tmp_path, {"password": URI}, _live(FAKE))
    service.set_settings.assert_not_called()  # type: ignore[attr-defined]
    assert result["resources_updated"] == 0
    _, service = _run("apply", tmp_path, {"password": URI}, _live(OTHER))
    assert _written(service)["password"] == FAKE
    assert OTHER not in repr(service.set_settings.call_args)  # type: ignore[attr-defined]


def test_password_never_logged_or_in_exception(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        _run("apply", tmp_path, {"username": "u", "password": URI}, _live(OTHER))
        _run("plan", tmp_path, {"username": "u", "password": URI}, _live(OTHER))
    assert FAKE not in caplog.text
    assert OTHER not in caplog.text
    with pytest.raises(InvalidConfigurationError) as exc:
        _run("apply", tmp_path, {"password": URI, "sync_items": ["bogus"]}, _live(OTHER))
    assert FAKE not in str(exc.value)
    assert OTHER not in str(exc.value)


def test_unknown_references_warn_at_plan_and_fail_before_write(tmp_path: Path) -> None:
    config = {"pfsync_interface": "opt99", "sync_items": ["rules", "bogus"]}
    diff, _ = _run("plan", tmp_path, config, _live())
    assert diff.warnings is not None
    assert len(diff.warnings) == 2
    service = HasyncSettingsService(MagicMock())
    service.client.request.return_value = _live()  # type: ignore[attr-defined]
    service.set_settings = MagicMock()  # type: ignore[method-assign]
    with patch(SERVICE_PATH) as cls, patch(SECRETS_CM, _cm()):
        cls.from_environment.return_value = service
        with pytest.raises(InvalidConfigurationError, match="opt99"):
            HasyncSettingsManager(tmp_path).apply("env", [_resource(**config)])
    service.set_settings.assert_not_called()


def test_destroy_ids_and_singleton(tmp_path: Path) -> None:
    manager = HasyncSettingsManager(tmp_path)
    result = manager.destroy("env", [_resource(username="u")])
    assert result == {"success": True, "resources_destroyed": 0, "resource_outcomes": []}
    assert manager.get_resource_ids("env", [_resource()]) == {"hasync.settings": "global"}
    with pytest.raises(Exception, match=r"hasync\.settings"):
        manager.plan("env", [_resource(), _resource()])


def test_migrate_delegates_to_service(tmp_path: Path) -> None:
    with patch(SERVICE_PATH) as cls:
        cls.from_environment.return_value.export_to_yaml.return_value = "yaml"
        assert HasyncSettingsManager(tmp_path).migrate("env") == "yaml"


def test_deletes_only_phase_does_nothing(tmp_path: Path) -> None:
    service = HasyncSettingsService(MagicMock())
    with patch(SERVICE_PATH) as cls:
        cls.from_environment.return_value = service
        result = HasyncSettingsManager(tmp_path).apply(
            "env", [_resource(username="u")], deletes_only=True
        )
    assert result["resource_outcomes"] == []
    service.client.request.assert_not_called()  # type: ignore[attr-defined]


RESET_FIELDS = {
    "synchronizetoip": "",
    "username": "",
    "password": "",
    "pfsyncpeerip": "",
    "pfsyncinterface": "",
    "pfsyncversion": "1400",
    "syncitems": "",
}


def _configured_live(password: str = OTHER) -> dict[str, Any]:
    return _live(
        password,
        username="fw-test-sync",
        pfsyncpeerip="192.0.2.2",
        synchronizetoip="192.0.2.2",
        pfsyncinterface={"": {"selected": 0}, "lan": {"selected": 1}},
        pfsyncversion={"1301": {"selected": 1}, "1400": {"selected": 0}},
        syncitems={"aliases": {"selected": 1}, "rules": {"selected": 0}},
    )


def test_reset_plans_update_with_redacted_password(tmp_path: Path) -> None:
    diff, _ = _run("plan", tmp_path, {"reset": True}, _configured_live())
    assert diff.updates is not None
    assert diff.updates[0]["password"] == REDACTED
    assert OTHER not in repr(diff)
    assert not diff.warnings


def test_reset_apply_writes_one_set_with_empty_fields(tmp_path: Path) -> None:
    result, service = _run("apply", tmp_path, {"reset": True}, _configured_live())
    service.set_settings.assert_called_once()  # type: ignore[attr-defined]
    written = _written(service)
    for wire, value in RESET_FIELDS.items():
        assert written[wire] == value
    assert written["disablepreempt"] == "0"
    assert result["resources_updated"] == 1
    service.reconfigure.assert_not_called()  # type: ignore[attr-defined]
    assert OTHER not in repr(service.set_settings.call_args)  # type: ignore[attr-defined]


def test_reset_noop_when_live_at_defaults(tmp_path: Path) -> None:
    diff, _ = _run("plan", tmp_path, {"reset": True}, _live(""))
    assert diff.is_empty
    assert not diff.warnings
    result, service = _run("apply", tmp_path, {"reset": True}, _live(""))
    service.set_settings.assert_not_called()  # type: ignore[attr-defined]
    assert result["resource_outcomes"] == []


@pytest.mark.parametrize("password", [OTHER, "*****"])
def test_reset_updates_when_only_password_is_set(tmp_path: Path, password: str) -> None:
    diff, _ = _run("plan", tmp_path, {"reset": True}, _live(password))
    assert diff.updates == [
        {
            "synchronize_to_ip": "",
            "username": "",
            "password": REDACTED,
            "pfsync_peer_ip": "",
            "pfsync_interface": "",
            "pfsync_version": "1400",
            "sync_items": "",
        }
    ]
    _, service = _run("apply", tmp_path, {"reset": True}, _live(password))
    assert _written(service)["password"] == ""


def test_reset_false_behaves_as_absent(tmp_path: Path) -> None:
    diff, _ = _run("plan", tmp_path, {"reset": False, "username": ""}, _live())
    assert diff.is_empty


def test_reset_secret_not_in_logs_or_exceptions(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        _run("apply", tmp_path, {"reset": True}, _configured_live())
        _run("plan", tmp_path, {"reset": True}, _configured_live())
    assert OTHER not in caplog.text
    with pytest.raises(InvalidConfigurationError) as exc:
        _run("apply", tmp_path, {"reset": True, "password": URI}, _configured_live())
    assert FAKE not in str(exc.value)
    assert OTHER not in str(exc.value)


def _shown(diff: Any) -> list[Any]:
    return diff.describe_changes("hasync.settings")[0].fields  # type: ignore[no-any-return]


def test_plan_deltas_carry_live_and_desired_values(tmp_path: Path) -> None:
    diff, _ = _run("plan", tmp_path, {"pfsync_peer_ip": "192.0.2.2"}, _live())
    assert [(d.field, d.old, d.new) for d in diff.deltas] == [("pfsync_peer_ip", "", "192.0.2.2")]
    change = _shown(diff)[0]
    assert (change.name, change.old, change.new, change.hidden) == (
        "pfsync_peer_ip",
        "",
        "192.0.2.2",
        False,
    )


@pytest.mark.parametrize(
    ("config", "live_password"),
    [
        ({"username": "u", "password": URI}, ""),
        ({"username": "u", "password": URI, "update_password": True}, "*********"),
        ({"username": "u", "password": URI}, OTHER),
        ({"reset": True}, OTHER),
    ],
)
def test_password_and_username_stay_hidden(
    tmp_path: Path, config: dict[str, Any], live_password: str
) -> None:
    live = _live(live_password, username="live-user")
    diff, _ = _run("plan", tmp_path, config, live)
    by_name = {d.field: d for d in diff.deltas}
    assert "password" in by_name or config.get("update_password") is None
    for name in ("password", "username"):
        if name in by_name:
            assert (by_name[name].old, by_name[name].new) == (None, None)
    for change in _shown(diff):
        if change.name in ("password", "username"):
            assert change.hidden
    text = repr(diff.deltas) + repr(_shown(diff)) + repr(diff.updates)
    for secret in (FAKE, OTHER, "live-user"):
        assert secret not in text


def test_same_diff_gives_same_fingerprint(tmp_path: Path) -> None:
    from infrafoundry.core.approved_plan import plan_fingerprint
    from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner

    def material(diff: Any) -> dict[str, Any]:
        return OPNsenseDirectRunner._diff_material("hasync.settings", diff)

    config = {"pfsync_peer_ip": "192.0.2.2", "username": "u", "password": URI}
    first, _ = _run("plan", tmp_path, config, _live(""))
    second, _ = _run("plan", tmp_path, config, _live(""))
    key = b"k" * 32
    assert plan_fingerprint(key, material(first)) == plan_fingerprint(key, material(second))
    other, _ = _run("plan", tmp_path, {**config, "pfsync_peer_ip": "192.0.2.3"}, _live(""))
    assert plan_fingerprint(key, material(first)) != plan_fingerprint(key, material(other))
