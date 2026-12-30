"""Unit tests for ``InterfaceAssignmentManager`` (full-CRUD, #720).

Coverage:
    - plan delegates to InterfaceAssignmentService.compute_diff.
    - apply runs SSH-credential pre-flight + installer.ensure_installed
      before any service call, then delegates to apply_diff.
    - apply emits ``ResourceOutcome`` entries for adds/updates/deletes
      with the address shape ``opnsense_interface_assignment.{name}``.
    - destroy honors ``lock: true`` per-resource (locked_skipped count).
    - get_resource_ids maps operator names to live identifiers.
    - list/migrate delegate to the service.
    - The pre-flight credential check raises a clear actionable
      RuntimeError when credentials are missing.
"""

from __future__ import annotations

import dataclasses
import socket
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest

from infrafoundry.core.connect_address import (
    connect_address_for,
    connect_addresses,
    reset_for_tests,
)
from infrafoundry.core.exceptions import APIError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.components.interface_assignment import (
    InterfaceAssignmentManager,
)
from infrafoundry.providers.opnsense.services._credentials import reset_warning_state_for_tests
from infrafoundry.providers.opnsense.services.interface_assignment import (
    ApplyDiffResult,
    Diff,
    InterfaceAssignmentConfig,
    InterfaceAssignmentService,
    LiveInterfaceAssignment,
)
from tests.helpers.mocks import opnsense_client_mock

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resource(
    name: str,
    *,
    device: str = "vtnet1",
    description: str = "",
    extra: dict[str, Any] | None = None,
) -> ResourceConfig:
    config: dict[str, Any] = {"device": device, "description": description}
    if extra:
        config.update(extra)
    return ResourceConfig(
        name=name, type="interfaces.assignments", provider="opnsense", config=config
    )


def _live(identifier: str, device: str = "vtnet1") -> LiveInterfaceAssignment:
    return LiveInterfaceAssignment(
        identifier=identifier,
        device=device,
        description=identifier.upper(),
        is_physical=True,
        ipv4={},
        ipv6={},
        macaddr="00:11:22:33:44:55",
        mtu=1500,
    )


def _cfg(name: str, *, device: str = "vtnet1", description: str = "") -> InterfaceAssignmentConfig:
    return InterfaceAssignmentConfig(name=name, device=device, description=description)


SERVICE_PATH = (
    "infrafoundry.providers.opnsense.components.interface_assignment.InterfaceAssignmentService"
)
INSTALLER_PATH = "infrafoundry.providers.opnsense.components.interface_assignment.installer"


def _make_service_mock(
    *,
    live: list[LiveInterfaceAssignment] | None = None,
    diff: Diff | None = None,
    apply_result: ApplyDiffResult | None = None,
) -> MagicMock:
    """Build a mocked ``InterfaceAssignmentService`` with sensible defaults."""
    service = MagicMock()
    service.list.return_value = live if live is not None else []
    service.compute_diff.return_value = diff if diff is not None else Diff()
    service.apply_diff.return_value = (
        apply_result if apply_result is not None else ApplyDiffResult()
    )
    return service


_SSH_ENV_VARS = (
    "OPNSENSE_SSH_HOST",
    "OPNSENSE_SSH_USER",
    "OPNSENSE_SSH_PORT",
    "OPNSENSE_SSH_KEY",
    "OPNSENSE_API_URL",
    "INFRAFOUNDRY_ALLOW_ENV_OVERRIDE",
)


@pytest.fixture(autouse=True)
def provider_settings(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Isolate SSH resolution from the real environment and settings files.

    Clears the SSH/API env vars and the override gate, and patches the
    manager's settings loader to return a mutable dict (initially just an
    ``api_url``) that tests may edit.
    """
    for var in _SSH_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    reset_warning_state_for_tests()
    settings: dict[str, Any] = {"api_url": "https://fw.test"}
    monkeypatch.setattr(
        InterfaceAssignmentManager,
        "_load_provider_settings",
        lambda self, env_name, provider_name: settings,
    )

    # Keep the cutover check's api_url hostname lookup offline: an unresolvable
    # name means "no management address detected". Tests that need a resolution
    # patch socket.getaddrinfo themselves.
    def _no_dns(*_args: Any, **_kwargs: Any) -> Any:
        raise socket.gaierror("name resolution disabled in tests")

    monkeypatch.setattr(socket, "getaddrinfo", _no_dns)
    return settings


@pytest.fixture
def ssh_env() -> None:
    """Marker for tests that write: the autouse settings already carry an ``api_url``."""


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------


class TestPlan:
    def test_plan_returns_diff(self, tmp_path: Path) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        diff = Diff(adds=[_cfg("opt5", device="em0")])
        service_mock = _make_service_mock(diff=diff)
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            result = manager.plan("test-env", [_resource("opt5", device="em0")])
        assert result.adds == diff.adds
        svc_cls.from_environment.assert_called_once_with("test-env", "opnsense", tmp_path)

    def test_plan_threads_add_only(self, tmp_path: Path) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff())
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            manager.plan("test-env", [_resource("opt5")], add_only=True)
        assert service_mock.compute_diff.call_args.kwargs["add_only"] is True

    def test_plan_does_not_call_installer(self, tmp_path: Path) -> None:
        # plan is read-only — must not run the installer.
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff())
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.plan("test-env", [_resource("opt5")])
        inst.ensure_installed.assert_not_called()


# ---------------------------------------------------------------------------
# absent-device assignment (#1499): real service over a mock client
# ---------------------------------------------------------------------------


def _absent_device_client() -> Any:
    """Client whose ``interfacesInfo`` omits ``opt2`` while ``searchItem`` lists it."""
    client = opnsense_client_mock()

    def _request(method: str, path: str, **_: Any) -> dict[str, Any]:
        if path.endswith("searchItem"):
            return {
                "rows": [
                    {
                        "name": "opt2",
                        "device": "wg0",
                        "description": "tunnel",
                        "ipv4Type": "none",
                        "ipv6Type": "none",
                    }
                ]
            }
        if path.endswith("interfacesInfo"):
            return {"rows": []}
        return {"result": "deleted"}

    client.request.side_effect = _request
    return client


class TestAbsentDeviceAssignment:
    def test_plan_sees_assignment_on_absent_device(self, tmp_path: Path) -> None:
        service = InterfaceAssignmentService(_absent_device_client())
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = InterfaceAssignmentManager(tmp_path).plan(
                "test-env", [_resource("opt2", device="wg0", description="tunnel")]
            )
        assert diff.is_empty

    def test_destroy_deletes_assignment_on_absent_device(self, tmp_path: Path) -> None:
        client = _absent_device_client()
        service = InterfaceAssignmentService(client)
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH):
            svc_cls.from_environment.return_value = service
            result = InterfaceAssignmentManager(tmp_path).destroy(
                "test-env", [_resource("opt2", device="wg0", description="tunnel")]
            )
        assert result["resources_destroyed"] == 1
        client.request.assert_any_call("POST", "interfaces/assign_settings/delItem/opt2")


# ---------------------------------------------------------------------------
# unmanaged address stack (#1902): real service over a mock client
# ---------------------------------------------------------------------------


def _static_opt1_client() -> Any:
    """Client whose ``interfacesInfo`` row carries a static ``config`` node and ``idassoc6``."""
    client = opnsense_client_mock()

    def _request(method: str, path: str, **_: Any) -> dict[str, Any]:
        if path.endswith("interfacesInfo"):
            return {
                "rows": [
                    {
                        "identifier": "opt1",
                        "device": "vtnet1",
                        "description": "old",
                        "is_physical": True,
                        "ipv4": [{"ipaddr": "192.0.2.1/24"}],
                        "ipv6": [{"ipaddr": "2001:db8::1/64"}],
                        "config": {
                            "enable": "1",
                            "ipaddr": "192.0.2.1",
                            "subnet": "24",
                            "ipaddrv6": "idassoc6",
                            "subnetv6": "64",
                            "track6-interface": "wan",
                        },
                    }
                ]
            }
        if path.endswith("searchItem"):
            return {"rows": []}
        return {"result": "saved"}

    client.request.side_effect = _request
    return client


class TestUnmanagedStack:
    def test_plan_is_empty_for_ipv4_empty_block(self, tmp_path: Path) -> None:
        service = InterfaceAssignmentService(_static_opt1_client())
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service
            diff = InterfaceAssignmentManager(tmp_path).plan(
                "test-env", [_resource("opt1", description="old", extra={"ipv4": {}})]
            )
        assert diff.is_empty

    def test_apply_after_description_change_sends_keep(self, tmp_path: Path, ssh_env: None) -> None:
        client = _static_opt1_client()
        service = InterfaceAssignmentService(client)
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH):
            svc_cls.from_environment.return_value = service
            result = InterfaceAssignmentManager(tmp_path).apply(
                "test-env", [_resource("opt1", description="new", extra={"ipv4": {}})]
            )
        assert result["resources_updated"] == 1
        set_calls = [c for c in client.request.call_args_list if "setItem" in c.args[1]]
        assert len(set_calls) == 1
        assign = set_calls[0].kwargs["data"]["assign"]
        assert assign["ipv4Type"] == "keep"
        assert assign["ipv6Type"] == "keep"


# ---------------------------------------------------------------------------
# apply — pre-flight order + happy path
# ---------------------------------------------------------------------------


class TestApply:
    def test_apply_runs_installer_before_service(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        diff = Diff(adds=[_cfg("opt5", device="em0")])
        service_mock = _make_service_mock(diff=diff, apply_result=ApplyDiffResult(created=1))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.apply("test-env", [_resource("opt5", device="em0")])
        inst.ensure_installed.assert_called_once()
        # Service was constructed *after* installer ran (installer does
        # not raise in the mocked path).
        svc_cls.from_environment.assert_called_once_with("test-env", "opnsense", tmp_path)

    def test_apply_returns_full_counts_on_success(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        diff = Diff(adds=[_cfg("opt5")])
        service_mock = _make_service_mock(
            diff=diff,
            apply_result=ApplyDiffResult(created=1),
        )
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt5")])
        assert result["success"] is True
        assert result["resources_created"] == 1
        assert result["resources_updated"] == 0
        assert result["resources_deleted"] == 0
        # No failure → no `message` field.
        assert "message" not in result

    def test_apply_emits_add_outcome(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        diff = Diff(adds=[_cfg("opt5", device="em0")])
        service_mock = _make_service_mock(diff=diff, apply_result=ApplyDiffResult(created=1))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt5", device="em0")])
        outcomes = result["resource_outcomes"]
        assert len(outcomes) == 1
        assert outcomes[0].action == "add"
        assert outcomes[0].resource_name == "opt5"
        assert outcomes[0].address == "opnsense_interface_assignment.opt5"

    def test_apply_emits_update_outcome(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        live = _live("opt3", device="em0")
        want = _cfg("opt3", device="em1", description="new")
        diff = Diff(updates=[(live, want)])
        service_mock = _make_service_mock(diff=diff, apply_result=ApplyDiffResult(updated=1))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt3", device="em1")])
        outcomes = result["resource_outcomes"]
        assert len(outcomes) == 1
        assert outcomes[0].action == "update"
        assert outcomes[0].resource_name == "opt3"
        assert outcomes[0].address == "opnsense_interface_assignment.opt3"

    def test_apply_emits_delete_outcome_with_live_identifier(
        self, tmp_path: Path, ssh_env: None
    ) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        live = _live("opt9", device="em7")
        diff = Diff(deletes=[live])
        service_mock = _make_service_mock(diff=diff, apply_result=ApplyDiffResult(deleted=1))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [])
        outcomes = result["resource_outcomes"]
        assert len(outcomes) == 1
        assert outcomes[0].action == "delete"
        assert outcomes[0].resource_name == "opt9"
        assert outcomes[0].address == "opnsense_interface_assignment.opt9"

    def test_apply_threads_add_only(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff())
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.apply("test-env", [_resource("opt5")], add_only=True)
        assert service_mock.compute_diff.call_args.kwargs["add_only"] is True

    # ------------------------------------------------------------------
    # SSH pre-flight
    # ------------------------------------------------------------------

    def test_apply_raises_when_ssh_credentials_missing(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        # No ssh_host and no api_url: no host can resolve.
        provider_settings.clear()
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff(adds=[_cfg("opt5")]))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError) as exc_info:
                manager.apply("test-env", [_resource("opt5")])
            assert "SSH credentials" in str(exc_info.value)
            assert "OPNSENSE_SSH_HOST" in str(exc_info.value)
            # Installer and writes must not run when the pre-flight raises.
            inst.ensure_installed.assert_not_called()
            service_mock.apply_diff.assert_not_called()

    def test_apply_passes_when_only_api_url_set(self, tmp_path: Path) -> None:
        # The settings api_url alone is enough: the SSH host is its hostname.
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff(adds=[_cfg("opt5")]))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.apply("test-env", [_resource("opt5")])
        inst.ensure_installed.assert_called_once()
        target = inst.ensure_installed.call_args.args[0]
        assert target.host == "fw.test"

    def test_apply_passes_settings_ssh_host_to_installer(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        # WAN-443 / LAN-SSH case: the API host is not where sshd listens.
        provider_settings.update(
            {"api_url": "https://192.0.2.1", "ssh_host": "198.51.100.250", "ssh_user": "admin"}
        )
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff(adds=[_cfg("opt5")]))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.apply("test-env", [_resource("opt5")])
        inst.ensure_installed.assert_called_once()
        target = inst.ensure_installed.call_args.args[0]
        assert target.host == "198.51.100.250"
        assert target.user == "admin"

    def test_apply_ssh_target_uses_connect_address_over_ssh_host(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings.update({"api_url": "https://198.51.100.1", "ssh_host": "198.51.100.250"})
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff(adds=[_cfg("opt5")]))
        reset_for_tests()
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
            connect_addresses({"opnsense": "192.0.2.1"}),
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.apply("test-env", [_resource("opt5")])
        assert inst.ensure_installed.call_args.args[0].host == "192.0.2.1"

    def test_apply_ignores_ungated_env_ssh_host(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPNSENSE_SSH_HOST", "203.0.113.9")
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff(adds=[_cfg("opt5")]))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.apply("test-env", [_resource("opt5")])
        assert inst.ensure_installed.call_args.args[0].host == "fw.test"

    def test_apply_empty_diff_skips_preflight_and_install(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings.clear()
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(diff=Diff())
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt5")])
        inst.ensure_installed.assert_not_called()
        assert result["success"] is True

    def test_apply_lists_before_installing(self, tmp_path: Path, ssh_env: None) -> None:
        calls: list[str] = []
        service_mock = _make_service_mock(diff=Diff(adds=[_cfg("opt5")]))

        def _list() -> list[LiveInterfaceAssignment]:
            calls.append("list")
            return []

        def _apply_diff(_diff: Diff) -> ApplyDiffResult:
            calls.append("apply_diff")
            return ApplyDiffResult(created=1)

        service_mock.list.side_effect = _list
        service_mock.apply_diff.side_effect = _apply_diff
        manager = InterfaceAssignmentManager(tmp_path)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            inst.ensure_installed.side_effect = lambda _target: calls.append("install")
            manager.apply("test-env", [_resource("opt5")])
        assert calls == ["list", "install", "apply_diff"]

    # ------------------------------------------------------------------
    # Lockout pre-flight
    # ------------------------------------------------------------------

    def test_apply_refuses_on_lockout_conflict(self, tmp_path: Path, ssh_env: None) -> None:
        # Adding opt5 -> em0 but em0 is already bound to opt9.
        live = _live("opt9", device="em0")
        diff = Diff(adds=[_cfg("opt5", device="em0")])
        service_mock = _make_service_mock(live=[live], diff=diff)
        manager = InterfaceAssignmentManager(tmp_path)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="lockout"):
                manager.apply("test-env", [_resource("opt5", device="em0")])
        # No add was dispatched — the pre-flight fired before apply_diff.
        service_mock.apply_diff.assert_not_called()

    def test_apply_lockout_conflict_raises_before_install(
        self, tmp_path: Path, ssh_env: None
    ) -> None:
        live = _live("opt9", device="em0")
        diff = Diff(adds=[_cfg("opt5", device="em0")])
        service_mock = _make_service_mock(live=[live], diff=diff)
        manager = InterfaceAssignmentManager(tmp_path)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="lockout"):
                manager.apply("test-env", [_resource("opt5", device="em0")])
        inst.ensure_installed.assert_not_called()


# ---------------------------------------------------------------------------
# apply — deletes_only (runner delete phase, #1271)
# ---------------------------------------------------------------------------


class TestDeletesOnly:
    def test_split_marker(self) -> None:
        assert InterfaceAssignmentManager.SPLIT_DELETE_PHASE is True

    def test_deletes_only_drops_adds_and_updates(self, tmp_path: Path, ssh_env: None) -> None:
        live = _live("opt9", device="em7")
        diff = Diff(
            adds=[_cfg("opt5")],
            updates=[(_live("opt3"), _cfg("opt3", device="em1"))],
            deletes=[live],
        )
        service_mock = _make_service_mock(diff=diff, apply_result=ApplyDiffResult(deleted=1))
        manager = InterfaceAssignmentManager(tmp_path)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt5")], deletes_only=True)
        sent = service_mock.apply_diff.call_args.args[0]
        assert sent.adds == []
        assert sent.updates == []
        assert sent.deletes == [live]
        assert [o.action for o in result["resource_outcomes"]] == ["delete"]
        inst.ensure_installed.assert_called_once()

    def test_deletes_only_without_deletes_needs_no_ssh(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings.clear()
        service_mock = _make_service_mock(diff=Diff(adds=[_cfg("opt5")]))
        manager = InterfaceAssignmentManager(tmp_path)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt5")], deletes_only=True)
        inst.ensure_installed.assert_not_called()
        assert result["resource_outcomes"] == []

    def test_add_only_forward_pass_with_adds_installs_once(
        self, tmp_path: Path, ssh_env: None
    ) -> None:
        service_mock = _make_service_mock(
            diff=Diff(adds=[_cfg("opt5")]), apply_result=ApplyDiffResult(created=1)
        )
        manager = InterfaceAssignmentManager(tmp_path)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
        ):
            svc_cls.from_environment.return_value = service_mock
            manager.apply("test-env", [_resource("opt5")], add_only=True)
        inst.ensure_installed.assert_called_once()

    # ------------------------------------------------------------------
    # Partial-failure path
    # ------------------------------------------------------------------

    def test_apply_surfaces_partial_failure_message(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        diff = Diff(
            adds=[_cfg("opt5", device="em0"), _cfg("opt6", device="em1")],
        )
        # First add succeeds, second fails — service returns partial counts.
        partial = ApplyDiffResult(
            created=1,
            failure_message="add opt6: device collision",
        )
        service_mock = _make_service_mock(diff=diff, apply_result=partial)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply(
                "test-env",
                [_resource("opt5", device="em0"), _resource("opt6", device="em1")],
            )
        assert result["success"] is False
        assert result["resources_created"] == 1
        assert "device collision" in result["message"]
        assert "created=1" in result["message"]


# ---------------------------------------------------------------------------
# destroy
# ---------------------------------------------------------------------------


class TestDestroy:
    def test_destroy_deletes_matching_live(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        live = _live("opt5", device="em0")
        service_mock = _make_service_mock(live=[live])
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.destroy("test-env", [_resource("opt5", device="em0")])
        service_mock.delete.assert_called_once_with("opt5")
        assert result["resources_destroyed"] == 1
        assert result["locked_skipped"] == 0

    def test_destroy_skips_when_no_live_match(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = _make_service_mock(live=[])
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.destroy("test-env", [_resource("opt5", device="em0")])
        service_mock.delete.assert_not_called()
        assert result["resources_destroyed"] == 0

    def test_destroy_honors_lock(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        live = _live("lan", device="vtnet0")
        service_mock = _make_service_mock(live=[live])
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = manager.destroy(
                "test-env",
                [_resource("lan", device="vtnet0", extra={"lock": True})],
            )
        service_mock.delete.assert_not_called()
        assert result["locked_skipped"] == 1
        assert result["resources_destroyed"] == 0

    def test_destroy_raises_when_ssh_missing(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings.clear()
        manager = InterfaceAssignmentManager(tmp_path)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
            pytest.raises(RuntimeError, match="SSH credentials"),
        ):
            manager.destroy("test-env", [_resource("opt5")])
        inst.ensure_installed.assert_not_called()
        svc_cls.from_environment.assert_not_called()


# ---------------------------------------------------------------------------
# get_resource_ids
# ---------------------------------------------------------------------------


class TestGetResourceIds:
    def test_maps_resource_name_to_live_identifier(self, tmp_path: Path) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = MagicMock()
        service_mock.list.return_value = [_live("lan"), _live("wan", device="vtnet0")]
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            ids = manager.get_resource_ids(
                "test-env", [_resource("lan"), _resource("wan", device="vtnet0")]
            )
        assert ids == {"lan": "lan", "wan": "wan"}

    def test_omits_resources_without_live_match(self, tmp_path: Path) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = MagicMock()
        service_mock.list.return_value = [_live("lan")]
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            ids = manager.get_resource_ids("test-env", [_resource("lan"), _resource("opt99")])
        assert ids == {"lan": "lan"}

    def test_returns_empty_when_no_resources(self, tmp_path: Path) -> None:
        # Should not even hit the service when there's nothing to match.
        manager = InterfaceAssignmentManager(tmp_path)
        with patch(SERVICE_PATH) as svc_cls:
            ids = manager.get_resource_ids("test-env", [])
        assert ids == {}
        svc_cls.from_environment.assert_not_called()


# ---------------------------------------------------------------------------
# list / migrate
# ---------------------------------------------------------------------------


class TestList:
    def test_returns_service_results(self, tmp_path: Path) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        live = [_live("lan"), _live("wan", device="vtnet0")]
        service_mock = MagicMock()
        service_mock.list.return_value = live
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            result = manager.list("test-env")
        assert result == live


class TestMigrate:
    def test_delegates_to_service(self, tmp_path: Path) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        service_mock = MagicMock()
        service_mock.export_to_yaml.return_value = "resources: []\n"
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            yaml_str = manager.migrate("test-env")
        assert yaml_str == "resources: []\n"
        service_mock.export_to_yaml.assert_called_once()


# ---------------------------------------------------------------------------
# management address cutover (#1903)
# ---------------------------------------------------------------------------

OLD = "192.0.2.1"
NEW = "198.51.100.1"


def _mgmt_live(name: str = "lan", address: str = OLD) -> LiveInterfaceAssignment:
    return LiveInterfaceAssignment(
        identifier=name,
        device="em0",
        description="x",
        is_physical=True,
        ipv4={"ipaddr": address, "subnet": "24"},
        ipv6={},
        macaddr="",
        mtu=1500,
    )


def _mgmt_cfg(
    name: str = "lan", address: str = NEW, description: str = "x"
) -> InterfaceAssignmentConfig:
    return InterfaceAssignmentConfig(
        name=name,
        device="em0",
        description=description,
        ipv4_type="static",
        ipv4_address=address,
        ipv4_subnet=24,
        ipv6_type=None,
    )


def _mgmt_diff() -> Diff:
    return Diff(updates=[(_mgmt_live(), _mgmt_cfg())])


@pytest.fixture(autouse=True)
def _clean_overrides() -> Any:
    reset_for_tests()
    yield
    reset_for_tests()


class TestCutoverPlan:
    def test_plan_without_override_names_the_option(self, tmp_path: Path) -> None:
        # api_url still at the old address, no override: the connect address is the old one.
        provider_settings_url = "https://" + OLD
        service_mock = _make_service_mock(diff=_mgmt_diff())
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch.object(
                InterfaceAssignmentManager,
                "_load_provider_settings",
                lambda *_a: {"api_url": provider_settings_url},
            ),
        ):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="--connect-address"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])

    def test_plan_with_override_sets_cutover(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://{NEW}"
        service_mock = _make_service_mock(diff=_mgmt_diff())
        with patch(SERVICE_PATH) as svc_cls, connect_addresses({"opnsense": OLD}):
            svc_cls.from_environment.return_value = service_mock
            diff = InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])
        assert diff.cutover is not None
        assert diff.cutover_note is not None
        assert f"{OLD}/24 -> {NEW}/24" in diff.cutover_note

    def test_plan_with_override_and_stale_api_url_errors(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://{OLD}"
        service_mock = _make_service_mock(diff=_mgmt_diff())
        with patch(SERVICE_PATH) as svc_cls, connect_addresses({"opnsense": OLD}):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="api_url still points at"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])

    def test_hostname_api_url_is_resolved(
        self,
        tmp_path: Path,
        provider_settings: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        provider_settings["api_url"] = "https://fw-a.example.net"
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda host, port, *a, **k: [(socket.AF_INET, 0, 0, "", (OLD, 0))],
        )
        service_mock = _make_service_mock(diff=_mgmt_diff())
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="--connect-address"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])

    def test_unresolvable_hostname_gives_no_detection(
        self,
        tmp_path: Path,
        provider_settings: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        provider_settings["api_url"] = "https://fw-a.example.net"

        def _fail(*_a: Any, **_k: Any) -> Any:
            raise socket.gaierror("no such host")

        monkeypatch.setattr(socket, "getaddrinfo", _fail)
        service_mock = _make_service_mock(diff=_mgmt_diff())
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            diff = InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])
        assert diff.cutover is None


class TestCutoverApply:
    def test_apply_holds_back_the_management_address(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://{NEW}"
        service_mock = _make_service_mock(diff=_mgmt_diff())
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
            connect_addresses({"opnsense": OLD}),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = InterfaceAssignmentManager(tmp_path).apply("test-env", [_resource("lan")])
        sent = service_mock.apply_diff.call_args.args[0]
        assert sent.updates == []
        assert result["cutover_pending"] is True

    def test_other_changes_on_the_management_interface_send_keep(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://{NEW}"
        diff = Diff(updates=[(_mgmt_live(), _mgmt_cfg(description="new"))])
        service_mock = _make_service_mock(diff=diff)
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
            connect_addresses({"opnsense": OLD}),
        ):
            svc_cls.from_environment.return_value = service_mock
            InterfaceAssignmentManager(tmp_path).apply("test-env", [_resource("lan")])
        sent = service_mock.apply_diff.call_args.args[0]
        assert len(sent.updates) == 1
        payload = sent.updates[0][1].to_payload(for_update=True)["assign"]
        assert payload["ipv4Type"] == "keep"
        assert payload["description"] == "new"

    def test_apply_without_override_raises_before_any_write(self, tmp_path: Path) -> None:
        service_mock = _make_service_mock(diff=_mgmt_diff())
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH) as inst,
            patch.object(
                InterfaceAssignmentManager,
                "_load_provider_settings",
                lambda *_a: {"api_url": f"https://{OLD}"},
            ),
        ):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="--connect-address"):
                InterfaceAssignmentManager(tmp_path).apply("test-env", [_resource("lan")])
        service_mock.apply_diff.assert_not_called()
        inst.ensure_installed.assert_not_called()


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _cutover_setup(
    provider_settings: dict[str, Any], *, live_after: list[Any] | None = None
) -> tuple[MagicMock, MagicMock]:
    """Return ``(service_mock, poll_service)``; the poll's ``list`` follows ``live_after``."""
    provider_settings["api_url"] = f"https://{NEW}"
    service_mock = _make_service_mock(diff=_mgmt_diff())
    service_mock.set_address.return_value = {"result": "saved"}
    poll = MagicMock()
    poll.list.side_effect = live_after or [[_mgmt_live(address=NEW)]]
    return service_mock, poll


class TestApplyCutover:
    def test_happy_path(self, tmp_path: Path, provider_settings: dict[str, Any]) -> None:
        service_mock, poll = _cutover_setup(
            provider_settings,
            live_after=[httpx.ConnectError("refused"), [_mgmt_live(address=NEW)]],
        )
        clock = _Clock()
        seen_during_ssh: list[str | None] = []
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH) as inst:
            svc_cls.from_environment.return_value = service_mock
            svc_cls.return_value = poll
            inst.ensure_installed.side_effect = lambda target: seen_during_ssh.append(target.host)
            with connect_addresses({"opnsense": OLD}):
                result = InterfaceAssignmentManager(tmp_path).apply_cutover(
                    "test-env",
                    [_resource("lan")],
                    sleep=clock.sleep,
                    monotonic=clock.monotonic,
                )
                released = connect_address_for("opnsense")
        assert seen_during_ssh == [OLD]
        service_mock.set_address.assert_called_once_with("lan", NEW, 24, detach=True)
        assert released is None
        assert svc_cls.client_from_environment.call_args.kwargs["timeout"] == 10
        assert result["resources_updated"] == 1
        assert result["resource_outcomes"][0].action == "update"
        assert result["resource_outcomes"][0].resource_name == "lan"

    def test_lost_reply_still_polls(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        service_mock, poll = _cutover_setup(provider_settings)
        service_mock.set_address.side_effect = httpx.ReadTimeout("no reply")
        clock = _Clock()
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
            connect_addresses({"opnsense": OLD}),
        ):
            svc_cls.from_environment.return_value = service_mock
            svc_cls.return_value = poll
            result = InterfaceAssignmentManager(tmp_path).apply_cutover(
                "test-env", [_resource("lan")], sleep=clock.sleep, monotonic=clock.monotonic
            )
        assert result["resources_updated"] == 1

    @pytest.mark.parametrize("failure", ["result", "api_error"])
    def test_failed_set_address_raises_and_keeps_override(
        self, tmp_path: Path, provider_settings: dict[str, Any], failure: str
    ) -> None:
        service_mock, poll = _cutover_setup(provider_settings)
        if failure == "result":
            service_mock.set_address.return_value = {"result": "failed", "errorMessage": "bad"}
        else:
            service_mock.set_address.side_effect = APIError("boom")
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
            connect_addresses({"opnsense": OLD}),
        ):
            svc_cls.from_environment.return_value = service_mock
            svc_cls.return_value = poll
            with pytest.raises(RuntimeError, match="did not change"):
                InterfaceAssignmentManager(tmp_path).apply_cutover("test-env", [_resource("lan")])
            assert connect_address_for("opnsense") == OLD

    def test_timeout_names_both_addresses_and_console(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        service_mock, poll = _cutover_setup(provider_settings)
        poll.list.side_effect = httpx.ConnectError("refused")
        clock = _Clock()
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
            connect_addresses({"opnsense": OLD}),
        ):
            svc_cls.from_environment.return_value = service_mock
            svc_cls.return_value = poll
            with pytest.raises(RuntimeError) as excinfo:
                InterfaceAssignmentManager(tmp_path).apply_cutover(
                    "test-env", [_resource("lan")], sleep=clock.sleep, monotonic=clock.monotonic
                )
        message = str(excinfo.value)
        assert OLD in message
        assert NEW in message
        assert "console" in message

    def test_no_pending_cutover_returns_zero_counts(self, tmp_path: Path) -> None:
        service_mock = _make_service_mock(diff=Diff())
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH) as inst:
            svc_cls.from_environment.return_value = service_mock
            result = InterfaceAssignmentManager(tmp_path).apply_cutover(
                "test-env", [_resource("lan")]
            )
        assert result["resources_updated"] == 0
        service_mock.set_address.assert_not_called()
        inst.ensure_installed.assert_not_called()


# ---------------------------------------------------------------------------
# static IPv6 management address cutover (#1908)
# ---------------------------------------------------------------------------

OLD6 = "2001:db8::1"
NEW6 = "2001:db8::2"


def _mgmt_live6(address: str = OLD6) -> LiveInterfaceAssignment:
    return LiveInterfaceAssignment(
        identifier="lan",
        device="em0",
        description="x",
        is_physical=True,
        ipv4={},
        ipv6={"ipaddrv6": address, "subnetv6": "64"},
        macaddr="",
        mtu=1500,
    )


def _mgmt_cfg6(address: str = NEW6, description: str = "x") -> InterfaceAssignmentConfig:
    return InterfaceAssignmentConfig(
        name="lan",
        device="em0",
        description=description,
        ipv4_type=None,
        ipv6_type="static",
        ipv6_address=address,
        ipv6_subnet=64,
    )


def _mgmt_diff6(description: str = "x") -> Diff:
    return Diff(updates=[(_mgmt_live6(), _mgmt_cfg6(description=description))])


class TestCutoverPlanIpv6:
    def test_plan_with_override_sets_cutover(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://[{NEW6}]"
        service_mock = _make_service_mock(diff=_mgmt_diff6())
        with patch(SERVICE_PATH) as svc_cls, connect_addresses({"opnsense": OLD6}):
            svc_cls.from_environment.return_value = service_mock
            diff = InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])
        assert diff.cutover is not None
        assert diff.cutover_family == "ipv6"
        assert diff.cutover_note == (
            f"lan: {OLD6}/64 -> {NEW6}/64 last (management address cutover)"
        )

    def test_stale_api_url_errors(self, tmp_path: Path, provider_settings: dict[str, Any]) -> None:
        provider_settings["api_url"] = f"https://[{OLD6}]"
        service_mock = _make_service_mock(diff=_mgmt_diff6())
        with patch(SERVICE_PATH) as svc_cls, connect_addresses({"opnsense": OLD6}):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="api_url still points at"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])

    def test_no_override_names_the_option(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://[{OLD6}]"
        service_mock = _make_service_mock(diff=_mgmt_diff6())
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="--connect-address"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])


class TestCutoverApplyIpv6:
    def test_forward_pass_holds_back_the_address_and_sends_ipv6_keep(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://[{NEW6}]"
        service_mock = _make_service_mock(diff=_mgmt_diff6(description="new"))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
            connect_addresses({"opnsense": OLD6}),
        ):
            svc_cls.from_environment.return_value = service_mock
            result = InterfaceAssignmentManager(tmp_path).apply("test-env", [_resource("lan")])
        sent = service_mock.apply_diff.call_args.args[0]
        assert len(sent.updates) == 1
        payload = sent.updates[0][1].to_payload(for_update=True)["assign"]
        assert payload["ipv6Type"] == "keep"
        assert payload["description"] == "new"
        assert result["cutover_pending"] is True


def _cutover_setup6(
    provider_settings: dict[str, Any], *, live_after: list[Any] | None = None
) -> tuple[MagicMock, MagicMock]:
    provider_settings["api_url"] = f"https://[{NEW6}]"
    service_mock = _make_service_mock(diff=_mgmt_diff6())
    service_mock.set_address.return_value = {"result": "saved"}
    poll = MagicMock()
    poll.list.side_effect = live_after or [[_mgmt_live6(NEW6)]]
    return service_mock, poll


class TestApplyCutoverIpv6:
    def test_happy_path(self, tmp_path: Path, provider_settings: dict[str, Any]) -> None:
        service_mock, poll = _cutover_setup6(
            provider_settings,
            live_after=[httpx.ConnectError("refused"), [_mgmt_live6(NEW6)]],
        )
        clock = _Clock()
        seen: list[str | None] = []
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH) as inst:
            svc_cls.from_environment.return_value = service_mock
            svc_cls.return_value = poll
            inst.ensure_installed.side_effect = lambda target: seen.append(target.host)
            with connect_addresses({"opnsense": OLD6}):
                result = InterfaceAssignmentManager(tmp_path).apply_cutover(
                    "test-env",
                    [_resource("lan")],
                    sleep=clock.sleep,
                    monotonic=clock.monotonic,
                )
                released = connect_address_for("opnsense")
        assert seen == [OLD6]
        service_mock.set_address.assert_called_once_with("lan", NEW6, 64, detach=True)
        assert released is None
        assert result["resources_updated"] == 1

    def test_timeout_names_both_addresses(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        service_mock, poll = _cutover_setup6(provider_settings)
        poll.list.side_effect = httpx.ConnectError("refused")
        clock = _Clock()
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(INSTALLER_PATH),
            connect_addresses({"opnsense": OLD6}),
        ):
            svc_cls.from_environment.return_value = service_mock
            svc_cls.return_value = poll
            with pytest.raises(RuntimeError) as excinfo:
                InterfaceAssignmentManager(tmp_path).apply_cutover(
                    "test-env", [_resource("lan")], sleep=clock.sleep, monotonic=clock.monotonic
                )
        assert OLD6 in str(excinfo.value)
        assert NEW6 in str(excinfo.value)


class TestDisableLockoutGuard:
    """Disabling the interface that carries the connect address is refused (#2042)."""

    @staticmethod
    def _diff(enabled: bool) -> Diff:
        live = dataclasses.replace(_mgmt_live(), enabled=True)
        return Diff(updates=[(live, dataclasses.replace(_mgmt_cfg(address=OLD), enabled=enabled))])

    def test_plan_refuses_disabling_the_connect_interface(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://{OLD}"
        service_mock = _make_service_mock(diff=self._diff(enabled=False))
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="would disable the interface"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])

    def test_apply_refuses_before_writing(
        self, tmp_path: Path, provider_settings: dict[str, Any], ssh_env: None
    ) -> None:
        provider_settings["api_url"] = f"https://{OLD}"
        service_mock = _make_service_mock(diff=self._diff(enabled=False))
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="would disable the interface"):
                InterfaceAssignmentManager(tmp_path).apply("test-env", [_resource("lan")])
        service_mock.apply_diff.assert_not_called()

    def test_plan_allows_disabling_an_unrelated_interface(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = "https://192.0.2.200"
        service_mock = _make_service_mock(diff=self._diff(enabled=False))
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            diff = InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])
        assert len(diff.updates) == 1


class TestConnectionLockoutGuard:
    """A device change on the interface the run connects through is refused (#2147)."""

    @staticmethod
    def _moved_diff(address: str = NEW) -> Diff:
        want = dataclasses.replace(_mgmt_cfg(address=address), device="em9")
        return Diff(updates=[(_mgmt_live(), want)])

    def test_plan_refuses(self, tmp_path: Path, provider_settings: dict[str, Any]) -> None:
        provider_settings["api_url"] = f"https://{OLD}"
        service_mock = _make_service_mock(diff=self._moved_diff(OLD))
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="changing the device"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])

    def test_find_cutover_refuses(self, tmp_path: Path, provider_settings: dict[str, Any]) -> None:
        provider_settings["api_url"] = f"https://{OLD}"
        service_mock = _make_service_mock(diff=self._moved_diff(OLD))
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="changing the device"):
                InterfaceAssignmentManager(tmp_path).find_cutover("test-env", [_resource("lan")])

    def test_apply_refuses_before_any_write(
        self, tmp_path: Path, provider_settings: dict[str, Any], ssh_env: None
    ) -> None:
        provider_settings["api_url"] = f"https://{OLD}"
        service_mock = _make_service_mock(diff=self._moved_diff(OLD))
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH) as inst:
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="changing the device"):
                InterfaceAssignmentManager(tmp_path).apply("test-env", [_resource("lan")])
        service_mock.apply_diff.assert_not_called()
        inst.ensure_installed.assert_not_called()

    def test_device_plus_address_change_is_refused_with_the_override(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = f"https://{NEW}"
        service_mock = _make_service_mock(diff=self._moved_diff())
        with patch(SERVICE_PATH) as svc_cls, connect_addresses({"opnsense": OLD}):
            svc_cls.from_environment.return_value = service_mock
            with pytest.raises(RuntimeError, match="changing the device"):
                InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])

    def test_override_at_another_interface_passes(
        self, tmp_path: Path, provider_settings: dict[str, Any]
    ) -> None:
        provider_settings["api_url"] = "https://192.0.2.200"
        service_mock = _make_service_mock(diff=self._moved_diff())
        with patch(SERVICE_PATH) as svc_cls, connect_addresses({"opnsense": "192.0.2.200"}):
            svc_cls.from_environment.return_value = service_mock
            diff = InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])
        assert len(diff.updates) == 1

    def test_unresolvable_api_url_does_not_block(self, tmp_path: Path) -> None:
        service_mock = _make_service_mock(diff=self._moved_diff())
        with patch(SERVICE_PATH) as svc_cls:
            svc_cls.from_environment.return_value = service_mock
            diff = InterfaceAssignmentManager(tmp_path).plan("test-env", [_resource("lan")])
        assert len(diff.updates) == 1


class TestApplyWarnings:
    def test_controller_warnings_reach_the_apply_result(
        self, tmp_path: Path, ssh_env: None
    ) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        diff = Diff(updates=[(_live("opt1"), _cfg("opt1"))])
        service_mock = _make_service_mock(
            diff=diff,
            apply_result=ApplyDiffResult(updated=1, warnings=["opt1: may keep its old address"]),
        )
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt1")])
        assert result["warnings"] == ["opt1: may keep its old address"]

    def test_no_warnings_key_without_warnings(self, tmp_path: Path, ssh_env: None) -> None:
        manager = InterfaceAssignmentManager(tmp_path)
        diff = Diff(adds=[_cfg("opt5")])
        service_mock = _make_service_mock(diff=diff, apply_result=ApplyDiffResult(created=1))
        with patch(SERVICE_PATH) as svc_cls, patch(INSTALLER_PATH):
            svc_cls.from_environment.return_value = service_mock
            result = manager.apply("test-env", [_resource("opt5")])
        assert "warnings" not in result
