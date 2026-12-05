"""Plan and apply skip an offline transient instance, never a failing one (#1753)."""

from __future__ import annotations

import io
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from infrafoundry.core import transient
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import ConfigValidationError, DeploymentError
from infrafoundry.core.orchestrator_workflows import (
    ApplyOrchestrator,
    PlanOrchestrator,
    ProviderResourceBatch,
)
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.state import DeploymentStatus
from infrafoundry.core.transient import Endpoint, TransientOfflineError

TRAVEL = "openwrt@travel-router"


def _resource(name: str, provider: str) -> ResourceConfig:
    return ResourceConfig(name=name, provider=provider, type="file", config={"id": name})


def _env_config(transient_value: Any = True) -> Any:
    settings = {
        "openwrt": {
            "primary": "office",
            "devices": {
                "office": {"address": "192.0.2.1"},
                "travel-router": {"address": "198.51.100.2", "transient": transient_value},
            },
        }
    }
    return EnvironmentConfig(name="dev", provider_settings=settings)


def _provider() -> MagicMock:
    provider = MagicMock()
    provider.reachability_endpoint.return_value = Endpoint("198.51.100.2", 22, 5.0)
    provider.generate_ansible = MagicMock()
    return provider


def _build(
    *,
    env_config: Any,
    runner_result: dict[str, Any] | None = None,
    ids: tuple[str, ...] = ("openwrt", TRAVEL),
) -> tuple[PlanOrchestrator, io.StringIO, MagicMock, dict[str, MagicMock], MagicMock]:
    buffer = io.StringIO()
    state_manager = MagicMock()
    state_manager.create_deployment.return_value = 7
    state_manager.get_managed_resources.return_value = []
    runner = MagicMock()
    runner.priority = 0
    runner.is_iac_runner = True
    runner.plan = MagicMock(return_value=runner_result or {"success": True})
    registry = MagicMock()
    registry.list_runners.return_value = ["ansible"]
    registry.create_runner.return_value = runner
    providers = {pid: _provider() for pid in ids}
    by_provider = {pid: [_resource(f"r-{i}", pid)] for i, pid in enumerate(ids)}

    orchestrator = PlanOrchestrator(
        Console(file=buffer, width=200),
        state_manager,
        MagicMock(),
        registry,
        get_providers=lambda: cast(Any, providers),
        load_resources=lambda env: ([r for rs in by_provider.values() for r in rs], by_provider),
        iter_provider_batches=lambda rbp, filt, rev, env: [
            ProviderResourceBatch(pid, rbp[pid], 1) for pid in rbp
        ],
        validate_resources=MagicMock(),
        has_policies=lambda: False,
        check_policies=MagicMock(),
        secret_manager_factory=MagicMock(),
        get_current_user=lambda: "tester",
        fail_on_missing_secrets=False,
        get_runner_priorities=lambda _: {},
        load_environment=lambda env: env_config,
    )
    return orchestrator, buffer, state_manager, providers, runner


def _plan(orchestrator: PlanOrchestrator, **kwargs: Any) -> dict[str, Any]:
    return orchestrator.plan(
        env_name="dev", dry_run=False, resource_filter=None, enforce_policies=False, **kwargs
    )


class TestPlan:
    def test_offline_transient_is_skipped_and_the_rest_planned(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection timed out")
        orchestrator, buffer, state, providers, runner = _build(env_config=_env_config())

        results = _plan(orchestrator)

        assert results[TRAVEL] == {"skipped": "offline", "reason": "connection timed out"}
        assert results["openwrt"]["resources"] == 1
        assert runner.plan.call_count == 1
        assert runner.plan.call_args.args[0] is providers["openwrt"]
        tracked = [c.args for c in state.track_resource.call_args_list]
        assert all(TRAVEL not in args for args in tracked)
        state.update_deployment_status.assert_called_with(7, DeploymentStatus.COMPLETED)
        output = buffer.getvalue()
        assert f"{TRAVEL}: offline, skipped (connection timed out)" in output
        assert f"Skipped (offline, not checked): {TRAVEL}" in output

    def test_strict_raises_without_traceback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection refused")
        orchestrator, buffer, state, _, _ = _build(env_config=_env_config())

        with pytest.raises(TransientOfflineError):
            _plan(orchestrator, strict=True)

        assert "Traceback" not in buffer.getvalue()
        assert state.update_deployment_status.call_args.args[1] is DeploymentStatus.FAILED

    def test_non_transient_failure_still_fails_without_probing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        probe = MagicMock(return_value="connection timed out")
        monkeypatch.setattr(transient, "probe_endpoint", probe)
        failure = {
            "success": False,
            "error": "the device is unreachable: Failed to connect to the host via ssh: "
            "Connection timed out",
        }
        orchestrator, _, _, _, _ = _build(
            env_config=_env_config(transient_value=False), runner_result=failure
        )

        with pytest.raises(DeploymentError):
            _plan(orchestrator)

        probe.assert_not_called()

    @pytest.mark.parametrize(
        "error", ["Host key verification failed.", "Permission denied (publickey)."]
    )
    def test_reachable_transient_still_fails_on_ssh_errors(
        self, monkeypatch: pytest.MonkeyPatch, error: str
    ) -> None:
        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: None)
        orchestrator, _, _, _, _ = _build(
            env_config=_env_config(), runner_result={"success": False, "error": error}
        )

        with pytest.raises(DeploymentError):
            _plan(orchestrator)

    def test_dry_run_does_not_probe(self, monkeypatch: pytest.MonkeyPatch) -> None:
        probe = MagicMock(return_value="connection timed out")
        monkeypatch.setattr(transient, "probe_endpoint", probe)
        orchestrator, _, _, _, _ = _build(env_config=_env_config())

        results = orchestrator.plan(
            env_name="dev", dry_run=True, resource_filter=None, enforce_policies=False
        )

        probe.assert_not_called()
        assert results[TRAVEL]["dry_run"] is True

    def test_invalid_transient_value_fails_before_any_runner(self) -> None:
        orchestrator, _, _, _, runner = _build(env_config=_env_config("yes"))

        with pytest.raises(ConfigValidationError, match="transient"):
            _plan(orchestrator)

        runner.plan.assert_not_called()


def _apply_orchestrator() -> tuple[ApplyOrchestrator, MagicMock, MagicMock]:
    state = MagicMock()
    state.create_deployment.return_value = 9
    serial = MagicMock(return_value={"openwrt": {"ok": True}})
    by_provider = {
        "openwrt": [_resource("a", "openwrt")],
        TRAVEL: [_resource("b", TRAVEL)],
    }
    orchestrator = ApplyOrchestrator(
        Console(file=io.StringIO()),
        state,
        MagicMock(),
        lambda env: ([r for rs in by_provider.values() for r in rs], by_provider),
        apply_serial=serial,
        apply_parallel=MagicMock(),
        get_current_user=lambda: "tester",
    )
    return orchestrator, serial, state


class TestApply:
    def test_skip_providers_are_dropped_before_the_executor(self) -> None:
        orchestrator, serial, _ = _apply_orchestrator()

        results = orchestrator.apply(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            parallel=False,
            max_workers=2,
            skip_providers=[TRAVEL],
        )

        assert list(serial.call_args.args[2]) == ["openwrt"]
        assert results[TRAVEL] == {"skipped": "offline"}

    def test_all_skipped_completes(self) -> None:
        orchestrator, serial, state = _apply_orchestrator()
        serial.return_value = {}

        results = orchestrator.apply(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            parallel=False,
            max_workers=2,
            skip_providers=["openwrt", TRAVEL],
        )

        assert serial.call_args.args[2] == {}
        assert set(results) == {"openwrt", TRAVEL}
        state.update_deployment_status.assert_called_with(9, DeploymentStatus.COMPLETED)


class TestPlanDeviceTargeting:
    """``--device`` selection composes with the transient offline probe (#1754)."""

    def test_device_selecting_an_offline_transient_is_skipped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection timed out")
        orchestrator, buffer, state, _, runner = _build(env_config=_env_config())

        results = _plan(orchestrator, provider_filter=[TRAVEL])

        assert results == {TRAVEL: {"skipped": "offline", "reason": "connection timed out"}}
        runner.plan.assert_not_called()
        state.update_deployment_status.assert_called_with(7, DeploymentStatus.COMPLETED)
        assert f"Skipped (offline, not checked): {TRAVEL}" in buffer.getvalue()

    def test_device_with_strict_fails_on_an_offline_transient(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection refused")
        orchestrator, _, state, _, runner = _build(env_config=_env_config())

        with pytest.raises(TransientOfflineError):
            _plan(orchestrator, provider_filter=[TRAVEL], strict=True)

        runner.plan.assert_not_called()
        assert state.update_deployment_status.call_args.args[1] is DeploymentStatus.FAILED

    def test_device_selecting_a_non_transient_is_never_probed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        probe = MagicMock(return_value="connection timed out")
        monkeypatch.setattr(transient, "probe_endpoint", probe)
        orchestrator, _, _, providers, runner = _build(env_config=_env_config())

        results = _plan(orchestrator, provider_filter=["openwrt"])

        assert list(results) == ["openwrt"]
        assert runner.plan.call_args.args[0] is providers["openwrt"]
        assert all(c.args[0].host != "198.51.100.2" for c in probe.call_args_list)
