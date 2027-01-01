"""Unit tests for DriftDetector."""

from types import SimpleNamespace
from typing import Any, ClassVar, cast
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.base_manager import BaseManager
from infrafoundry.core.drift_detector import DriftDetector
from infrafoundry.core.events import EventManager, EventType
from infrafoundry.core.runners.terraform_runner import TerraformRunner


@pytest.fixture
def mock_config_manager() -> MagicMock:
    """Create a mock config manager."""
    return MagicMock()


@pytest.fixture
def mock_runner_registry() -> MagicMock:
    """Create a mock runner registry."""
    return MagicMock()


@pytest.fixture
def mock_event_manager() -> MagicMock:
    """Create a mock event manager."""
    return MagicMock(spec=EventManager)


@pytest.fixture
def mock_providers() -> dict[str, Any]:
    """Create a mock providers dict."""
    return {}


@pytest.fixture
def drift_detector(
    mock_config_manager: MagicMock,
    mock_runner_registry: MagicMock,
    mock_event_manager: MagicMock,
    mock_providers: dict[str, Any],
) -> DriftDetector:
    """Create a DriftDetector instance for testing."""
    return DriftDetector(
        config_manager=mock_config_manager,
        runner_registry=mock_runner_registry,
        event_manager=mock_event_manager,
        providers=mock_providers,
    )


@pytest.mark.unit
class TestDriftDetector:
    """Tests for DriftDetector."""

    def test_inherits_from_base_manager(self, drift_detector: DriftDetector) -> None:
        """Test that DriftDetector inherits from BaseManager."""
        assert isinstance(drift_detector, BaseManager)
        # Should have BaseManager methods
        assert hasattr(drift_detector, "_log_info")
        assert hasattr(drift_detector, "_log_warning")
        assert hasattr(drift_detector, "_log_error")
        assert hasattr(drift_detector, "_log_debug")
        assert hasattr(drift_detector, "cleanup")

    def test_cleanup_method(self, drift_detector: DriftDetector) -> None:
        """Test that cleanup method works."""
        # cleanup() should not raise any exceptions
        drift_detector.cleanup()

    def test_context_manager(
        self,
        mock_config_manager: MagicMock,
        mock_runner_registry: MagicMock,
        mock_event_manager: MagicMock,
        mock_providers: dict[str, Any],
    ) -> None:
        """Test that DriftDetector can be used as context manager."""
        with DriftDetector(
            config_manager=mock_config_manager,
            runner_registry=mock_runner_registry,
            event_manager=mock_event_manager,
            providers=mock_providers,
        ) as detector:
            assert isinstance(detector, DriftDetector)
        # Exiting context should call cleanup without error

    def test_init_stores_dependencies(
        self,
        mock_config_manager: MagicMock,
        mock_runner_registry: MagicMock,
        mock_event_manager: MagicMock,
        mock_providers: dict[str, Any],
    ) -> None:
        """Test that __init__ properly stores dependencies."""
        detector = DriftDetector(
            config_manager=mock_config_manager,
            runner_registry=mock_runner_registry,
            event_manager=mock_event_manager,
            providers=mock_providers,
        )

        assert detector.config_manager is mock_config_manager
        assert detector.runner_registry is mock_runner_registry
        assert detector.event_manager is mock_event_manager
        assert detector.providers is mock_providers

    def test_detect_emits_started_event(
        self,
        mock_config_manager: MagicMock,
        mock_runner_registry: MagicMock,
        mock_event_manager: MagicMock,
        mock_providers: dict[str, Any],
    ) -> None:
        """Test that detect emits DRIFT_CHECK_STARTED event."""
        # Set up mocks
        mock_runner = MagicMock()
        mock_runner_registry.create_runner.return_value = mock_runner
        mock_config_manager.get_all_resources_all_providers.return_value = []

        detector = DriftDetector(
            config_manager=mock_config_manager,
            runner_registry=mock_runner_registry,
            event_manager=mock_event_manager,
            providers=mock_providers,
        )

        detector.detect("test-env")

        # Verify DRIFT_CHECK_STARTED was emitted
        calls = mock_event_manager.emit_event.call_args_list
        assert len(calls) >= 1
        first_call = calls[0]
        assert first_call[0][1] == "test-env"  # environment name

    def test_detect_returns_empty_dict_when_no_providers(
        self,
        mock_config_manager: MagicMock,
        mock_runner_registry: MagicMock,
        mock_event_manager: MagicMock,
        mock_providers: dict[str, Any],
    ) -> None:
        """Test that detect returns empty dict when no providers have resources."""
        # Set up mocks
        mock_runner = MagicMock()
        mock_runner_registry.create_runner.return_value = mock_runner
        mock_config_manager.get_all_resources_all_providers.return_value = []

        detector = DriftDetector(
            config_manager=mock_config_manager,
            runner_registry=mock_runner_registry,
            event_manager=mock_event_manager,
            providers=mock_providers,
        )

        results = detector.detect("test-env")

        assert results == {}

    def test_detect_uses_configured_iac_tool(
        self,
        mock_config_manager: MagicMock,
        mock_runner_registry: MagicMock,
        mock_event_manager: MagicMock,
        mock_providers: dict[str, Any],
    ) -> None:
        """Test that detect resolves the IaC tool from environment config."""
        from infrafoundry.core.config.models import EnvironmentConfig, IaCTool

        # Configure environment with opentofu
        env_config = EnvironmentConfig(name="test-env", iac_tool=IaCTool.OPENTOFU)
        mock_config_manager.load_environment.return_value = env_config

        mock_runner = MagicMock()
        mock_runner_registry.create_runner.return_value = mock_runner
        mock_config_manager.get_all_resources_all_providers.return_value = []

        detector = DriftDetector(
            config_manager=mock_config_manager,
            runner_registry=mock_runner_registry,
            event_manager=mock_event_manager,
            providers=mock_providers,
        )

        detector.detect("test-env")

        # Should create runner with "opentofu", not "terraform"
        mock_runner_registry.create_runner.assert_called_once_with("opentofu")

    def test_detect_defaults_to_terraform_when_no_env_config(
        self,
        mock_runner_registry: MagicMock,
        mock_event_manager: MagicMock,
        mock_providers: dict[str, Any],
    ) -> None:
        """Test that detect falls back to terraform when env config is missing."""
        mock_config_manager = MagicMock()
        mock_config_manager.load_environment.side_effect = FileNotFoundError("no config")
        mock_config_manager.get_all_resources_all_providers.return_value = []

        mock_runner = MagicMock()
        mock_runner_registry.create_runner.return_value = mock_runner

        detector = DriftDetector(
            config_manager=mock_config_manager,
            runner_registry=mock_runner_registry,
            event_manager=mock_event_manager,
            providers=mock_providers,
        )

        detector.detect("test-env")

        # Should fall back to "terraform"
        mock_runner_registry.create_runner.assert_called_once_with("terraform")


@pytest.mark.unit
class TestDriftDetectorUnparsedPlan:
    """An unparsable plan is reported as unknown drift, not as no drift (#1077)."""

    def _detect(
        self, plan_output: str, mock_runner_registry: MagicMock, mock_event_manager: MagicMock
    ) -> tuple[dict[str, Any], list[str], list[str]]:
        """Run ``detect`` on one provider whose plan prints ``plan_output``.

        Returns:
            The results, the warning messages and the info messages logged
        """
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError("no config")
        config_manager.get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider="proxmox")
        ]
        runner = TerraformRunner()
        mock_runner_registry.create_runner.return_value = runner
        detector = DriftDetector(
            config_manager=config_manager,
            runner_registry=mock_runner_registry,
            event_manager=mock_event_manager,
            providers={"proxmox": MagicMock()},
        )

        with (
            patch.object(runner, "plan", return_value={"success": True, "output": plan_output}),
            patch.object(detector, "_log_warning") as warn,
            patch.object(detector, "_log_info") as info,
        ):
            results = detector.detect("dev")

        warnings = [c.args[0] for c in warn.call_args_list]
        infos = [c.args[0] for c in info.call_args_list]
        return results, warnings, infos

    def test_unparsable_plan_warns_instead_of_reporting_no_drift(
        self, mock_runner_registry: MagicMock, mock_event_manager: MagicMock
    ) -> None:
        results, warnings, infos = self._detect(
            "Error: provider crashed", mock_runner_registry, mock_event_manager
        )

        assert results["proxmox"]["parsed"] is False
        assert results["proxmox"]["has_changes"] is False
        assert warnings == ["Could not determine drift for proxmox: Unable to parse plan output"]
        assert "No drift detected for proxmox" not in infos
        emitted = [c.args[0] for c in mock_event_manager.emit_event.call_args_list]
        assert EventType.DRIFT_DETECTED not in emitted

    def test_no_changes_plan_reports_no_drift(
        self, mock_runner_registry: MagicMock, mock_event_manager: MagicMock
    ) -> None:
        results, warnings, infos = self._detect(
            "No changes. Your infrastructure matches the configuration.",
            mock_runner_registry,
            mock_event_manager,
        )

        assert "parsed" not in results["proxmox"]
        assert warnings == []
        assert "No drift detected for proxmox" in infos


class _StubTerraformRunner(TerraformRunner):
    """Terraform runner whose plan reports no drift and records its calls."""

    calls: ClassVar[list[str]] = []

    def plan(self, provider: Any, **kwargs: Any) -> Any:
        type(self).calls.append(provider.name)
        return {"success": True, "has_changes": False}

    def parse_plan_for_drift(self, plan_result: Any) -> Any:
        return {"has_changes": False, "summary": "none"}


def _direct_detector(provider: Any, name: str) -> tuple[DriftDetector, MagicMock]:
    from infrafoundry.core.runners import (
        MikroTikRestRunner,
        OPNsenseDirectRunner,
        RunnerRegistry,
    )

    registry = RunnerRegistry()
    registry.register(OPNsenseDirectRunner)
    registry.register(MikroTikRestRunner)
    registry.register(_StubTerraformRunner, "terraform")
    config_manager = MagicMock()
    config_manager.load_environment.side_effect = FileNotFoundError
    config_manager.get_all_resources_all_providers.return_value = [SimpleNamespace(provider=name)]
    events = MagicMock(spec=EventManager)
    _StubTerraformRunner.calls = []
    return DriftDetector(config_manager, registry, events, {name: provider}), events


@pytest.mark.unit
class TestDirectRunnerDrift:
    """A provider with a drift-detectable direct runner skips Terraform."""

    def _mikrotik(self, tmp_path: Any, changes: tuple[str, ...]) -> Any:
        from infrafoundry.core.runners.mikrotik_rest_runner import MikroTikRestRunner
        from infrafoundry.providers.mikrotik import MikroTikProvider
        from infrafoundry.providers.mikrotik.components.diff import Change, TypeDiff
        from infrafoundry.providers.mikrotik.components.manager import MikroTikPlan

        diff = TypeDiff("interface.bridge.port")
        diff.changes = [
            Change(k, "interface.bridge.port", ("ether2",), "p2", "*1", {}, {"pvid": 11}, ("pvid",))
            for k in changes
        ]
        provider = MikroTikProvider(tmp_path, tmp_path / "generated")
        patches = (
            patch.object(provider, "rest_plan", return_value=MikroTikPlan({diff.type_name: diff})),
            patch.object(MikroTikRestRunner, "_load_resources", return_value=[]),
        )
        mocks = [p.start() for p in patches]
        return provider, patches, mocks[0]

    def test_out_of_band_pvid_change_is_drift(self, tmp_path: Any) -> None:
        provider, patches, rest_plan = self._mikrotik(tmp_path, ("update",))
        detector, events = _direct_detector(provider, "mikrotik")
        try:
            results = detector.detect("lab")
        finally:
            for p in patches:
                p.stop()

        assert results["mikrotik"]["has_changes"] is True
        assert results["mikrotik"]["to_change"] == 1
        assert provider._current_environment == "lab"
        assert rest_plan.call_args.kwargs["add_only"] is True
        assert _StubTerraformRunner.calls == []
        emitted = [c.args[0] for c in events.emit_event.call_args_list]
        assert EventType.DRIFT_DETECTED in emitted

    def test_clean_device_reports_no_drift(self, tmp_path: Any) -> None:
        provider, patches, _ = self._mikrotik(tmp_path, ())
        detector, events = _direct_detector(provider, "mikrotik")
        try:
            results = detector.detect("lab")
        finally:
            for p in patches:
                p.stop()

        assert results["mikrotik"]["has_changes"] is False
        emitted = [c.args[0] for c in events.emit_event.call_args_list]
        assert EventType.DRIFT_DETECTED not in emitted

    def test_managed_rows_reach_plan(self, tmp_path: Any) -> None:
        """Drift plans with the env's managed rows, as ``infra plan`` does (#1495)."""
        provider, patches, rest_plan = self._mikrotik(tmp_path, ("update",))
        detector, _ = _direct_detector(provider, "mikrotik")
        row = SimpleNamespace(
            resource_type="interface.bridge.port",
            name="p2",
            config={"name": "p2", "type": "interface.bridge.port", "provider": "mikrotik"},
        )
        state_manager = MagicMock()
        state_manager.get_managed_resources.return_value = [row]
        detector.state_manager = state_manager
        try:
            detector.detect("lab")
        finally:
            for p in patches:
                p.stop()

        state_manager.get_managed_resources.assert_called_once_with("lab", "mikrotik")
        managed = rest_plan.call_args.kwargs["managed_resources"]
        assert [r.name for r in managed["interface.bridge.port"]] == ["p2"]

    def test_no_state_manager_passes_no_managed_set(self, tmp_path: Any) -> None:
        """Without a state manager the plan call is unchanged."""
        provider, patches, rest_plan = self._mikrotik(tmp_path, ("update",))
        detector, _ = _direct_detector(provider, "mikrotik")
        try:
            detector.detect("lab")
        finally:
            for p in patches:
                p.stop()

        assert not rest_plan.call_args.kwargs.get("managed_resources")

    def test_provider_without_direct_hook_uses_terraform(self) -> None:
        provider = SimpleNamespace(name="proxmox", set_environment=lambda env: None)
        detector, _ = _direct_detector(provider, "proxmox")

        detector.detect("lab")

        assert _StubTerraformRunner.calls == ["proxmox"]

    def test_opnsense_is_planned_through_its_direct_runner(self, tmp_path: Any) -> None:
        """OPNsense reads drift through the API, not through its Terraform scaffold (#2029)."""
        from infrafoundry.core.runners import OPNsenseDirectRunner
        from infrafoundry.providers.opnsense import OPNsenseProvider

        provider = OPNsenseProvider(tmp_path, tmp_path / "generated")
        detector, _ = _direct_detector(provider, "opnsense")
        plan = {
            "success": True,
            "has_changes": True,
            "changes_summary": "1 to add",
            "output": '{"create": 1, "update": 0, "delete": 0}',
        }

        with patch.object(OPNsenseDirectRunner, "plan", return_value=plan) as direct_plan:
            results = detector.detect("lab")

        assert _StubTerraformRunner.calls == []
        assert direct_plan.call_args.kwargs["add_only"] is True
        assert direct_plan.call_args.kwargs["read_only"] is True
        assert results["opnsense"]["has_changes"] is True
        assert results["opnsense"]["to_add"] == 1

    def test_provider_class_without_direct_hook_keeps_terraform(self) -> None:
        """A provider whose class has no ``generate_opnsense_direct`` stays on Terraform."""
        provider = SimpleNamespace(
            name="opnsense",
            generate_opnsense_direct=lambda r: None,
            set_environment=lambda env: None,
        )
        detector, _ = _direct_detector(provider, "opnsense")

        detector.detect("lab")

        assert _StubTerraformRunner.calls == ["opnsense"]


@pytest.mark.unit
class TestOntapDirectRunnerDrift:
    """The ONTAP provider is drift-detected add-only through its direct runner (ADR-0042)."""

    def _detector(self, tmp_path: Any, kinds: tuple[str, ...]) -> tuple[Any, Any, Any, Any]:
        from infrafoundry.core.runners import OntapRestRunner, RunnerRegistry
        from infrafoundry.providers.ontap import OntapProvider
        from infrafoundry.providers.ontap.components.interface import Change, InterfaceDiff
        from infrafoundry.providers.ontap.components.manager import OntapPlan

        plan = OntapPlan()
        plan.diff = InterfaceDiff(
            changes=[Change(k, ("svm1", "lif1"), "lif1", "u1", {}, {}, ("address",)) for k in kinds]
        )
        provider = OntapProvider(tmp_path, tmp_path / "generated")
        registry = RunnerRegistry()
        registry.register(OntapRestRunner)
        registry.register(_StubTerraformRunner, "terraform")
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError
        config_manager.get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider="ontap")
        ]
        events = MagicMock(spec=EventManager)
        _StubTerraformRunner.calls = []
        detector = DriftDetector(config_manager, registry, events, {"ontap": provider})
        return detector, events, provider, (plan, OntapRestRunner)

    def test_out_of_band_change_is_drift_and_terraform_is_skipped(self, tmp_path: Any) -> None:
        detector, events, provider, (plan, runner_cls) = self._detector(tmp_path, ("update",))
        with (
            patch.object(provider, "rest_plan", return_value=plan) as rest_plan,
            patch.object(runner_cls, "_load_resources", return_value=[]),
        ):
            results = detector.detect("lab")

        assert results["ontap"]["has_changes"] is True
        assert results["ontap"]["to_change"] == 1
        assert provider._current_environment == "lab"
        assert rest_plan.call_args.kwargs["add_only"] is True
        assert _StubTerraformRunner.calls == []
        emitted = [c.args[0] for c in events.emit_event.call_args_list]
        assert EventType.DRIFT_DETECTED in emitted

    def test_converged_cluster_reports_no_drift(self, tmp_path: Any) -> None:
        detector, events, provider, (plan, runner_cls) = self._detector(tmp_path, ())
        with (
            patch.object(provider, "rest_plan", return_value=plan),
            patch.object(runner_cls, "_load_resources", return_value=[]),
        ):
            results = detector.detect("lab")

        assert results["ontap"]["has_changes"] is False
        emitted = [c.args[0] for c in events.emit_event.call_args_list]
        assert EventType.DRIFT_DETECTED not in emitted


@pytest.mark.unit
class TestAiqumDirectRunnerDrift:
    """The AIQUM provider is drift-detected add-only through its direct runner (#1378)."""

    def _detector(self, tmp_path: Any, kinds: tuple[str, ...]) -> tuple[Any, Any, Any, Any]:
        from infrafoundry.core.runners import AiqumRestRunner, RunnerRegistry
        from infrafoundry.providers.aiqum import AiqumProvider
        from infrafoundry.providers.aiqum.components.datasource import Change
        from infrafoundry.providers.aiqum.components.manager import AiqumPlan

        plan = AiqumPlan()
        plan.diff.changes = [Change(k, "cluster1-aiqum", "192.0.2.80") for k in kinds]
        provider = AiqumProvider(tmp_path, tmp_path / "generated")
        registry = RunnerRegistry()
        registry.register(AiqumRestRunner)
        registry.register(_StubTerraformRunner, "terraform")
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError
        config_manager.get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider="aiqum")
        ]
        events = MagicMock(spec=EventManager)
        _StubTerraformRunner.calls = []
        detector = DriftDetector(config_manager, registry, events, {"aiqum": provider})
        return detector, events, provider, (plan, AiqumRestRunner)

    def test_a_missing_data_source_is_drift_and_terraform_is_skipped(self, tmp_path: Any) -> None:
        detector, events, provider, (plan, runner_cls) = self._detector(tmp_path, ("create",))
        with (
            patch.object(provider, "rest_plan", return_value=plan) as rest_plan,
            patch.object(runner_cls, "_load_resources", return_value=[]),
        ):
            results = detector.detect("lab")

        assert results["aiqum"]["has_changes"] is True
        assert results["aiqum"]["to_add"] == 1
        assert rest_plan.call_args.kwargs["add_only"] is True
        assert _StubTerraformRunner.calls == []
        emitted = [c.args[0] for c in events.emit_event.call_args_list]
        assert EventType.DRIFT_DETECTED in emitted

    def test_converged_aiqum_reports_no_drift(self, tmp_path: Any) -> None:
        detector, _events, provider, (plan, runner_cls) = self._detector(tmp_path, ())
        with (
            patch.object(provider, "rest_plan", return_value=plan),
            patch.object(runner_cls, "_load_resources", return_value=[]),
        ):
            results = detector.detect("lab")

        assert results["aiqum"]["has_changes"] is False


class _EnvProvider:
    """Provider stand-in that scopes ``terraform_dir`` like ``ProviderBase``."""

    def __init__(self, name: str, base: Any, generate: bool = True) -> None:
        self.name = name
        self.base = base
        self.generate = generate
        self.terraform_dir = base / "terraform" / name
        self.env_calls: list[str] = []

    def set_environment(self, env_name: str) -> None:
        self.env_calls.append(env_name)
        self.terraform_dir = self.base / env_name / "terraform" / self.name
        if self.generate:
            self.terraform_dir.mkdir(parents=True, exist_ok=True)


class _DirRecordingRunner(_StubTerraformRunner):
    """Terraform stub that records the directory each plan sees and can fail."""

    dirs: ClassVar[list[Any]] = []
    fail_for: ClassVar[set[str]] = set()

    def plan(self, provider: Any, **kwargs: Any) -> Any:
        type(self).dirs.append(provider.terraform_dir)
        if provider.name in type(self).fail_for:
            raise RuntimeError(f"plan blew up for {provider.name}")
        return super().plan(provider, **kwargs)


def _multi_detector(providers: dict[str, Any]) -> tuple[DriftDetector, MagicMock]:
    from infrafoundry.core.runners import RunnerRegistry

    registry = RunnerRegistry()
    registry.register(_DirRecordingRunner, "terraform")
    config_manager = MagicMock()
    config_manager.load_environment.side_effect = FileNotFoundError
    config_manager.get_all_resources_all_providers.return_value = [
        SimpleNamespace(provider=n) for n in providers
    ]
    events = MagicMock(spec=EventManager)
    _StubTerraformRunner.calls = []
    _DirRecordingRunner.dirs = []
    _DirRecordingRunner.fail_for = set()
    return DriftDetector(config_manager, registry, events, providers), events


@pytest.mark.unit
class TestDriftDetectorPerProvider:
    """The Terraform path scopes the provider to the env; a failure stays per provider (#1488)."""

    def test_set_environment_runs_before_plan(self, tmp_path: Any) -> None:
        provider = _EnvProvider("proxmox", tmp_path)
        detector, _ = _multi_detector({"proxmox": provider})

        results = detector.detect("lab")

        assert provider.env_calls == ["lab"]
        assert _DirRecordingRunner.dirs == [tmp_path / "lab" / "terraform" / "proxmox"]
        assert results["proxmox"]["has_changes"] is False

    def test_failing_provider_does_not_stop_later_providers(self, tmp_path: Any) -> None:
        bad = _EnvProvider("proxmox", tmp_path)
        good = _EnvProvider("other", tmp_path)
        detector, events = _multi_detector({"proxmox": bad, "other": good})
        _DirRecordingRunner.fail_for = {"proxmox"}

        results = detector.detect("lab")

        assert results["proxmox"]["has_changes"] is False
        assert results["proxmox"]["parsed"] is False
        assert "plan blew up for proxmox" in results["proxmox"]["summary"]
        assert "other" in results
        assert _StubTerraformRunner.calls == ["other"]
        emitted = [c.args[0] for c in events.emit_event.call_args_list]
        assert emitted[-1] == EventType.DRIFT_CHECK_COMPLETED

    def test_empty_terraform_state_is_not_checked_and_the_next_provider_is(
        self, tmp_path: Any
    ) -> None:
        """An empty state with recorded resources reports not checked, not drift (#2028)."""
        from infrafoundry.core.exceptions import EmptyTerraformStateError

        seen: dict[str, Any] = {}

        class _Refusing(_DirRecordingRunner):
            def plan(self, provider: Any, **kwargs: Any) -> Any:
                seen[provider.name] = kwargs
                if provider.name == "proxmox":
                    raise EmptyTerraformStateError("state is empty")
                return super().plan(provider, **kwargs)

        bad = _EnvProvider("proxmox", tmp_path)
        good = _EnvProvider("other", tmp_path)
        detector, _ = _multi_detector({"proxmox": bad, "other": good})
        detector.runner_registry.register(_Refusing, "terraform")
        detector.state_manager = MagicMock()
        detector.state_manager.get_managed_resources.return_value = []

        results = detector.detect("lab")

        assert results["proxmox"]["parsed"] is False
        assert "state is empty" in results["proxmox"]["summary"]
        assert results["other"].get("parsed") is not False
        assert seen["proxmox"]["managed_resources"] == {}
        assert seen["proxmox"]["env_name"] == "lab"

    def test_failure_then_direct_runner_provider_still_checked(self, tmp_path: Any) -> None:
        from infrafoundry.core.runners import MikroTikRestRunner, RunnerRegistry
        from infrafoundry.core.runners.mikrotik_rest_runner import MikroTikRestRunner as Rest
        from infrafoundry.providers.mikrotik import MikroTikProvider
        from infrafoundry.providers.mikrotik.components.diff import TypeDiff
        from infrafoundry.providers.mikrotik.components.manager import MikroTikPlan

        bad = _EnvProvider("proxmox", tmp_path)
        mikrotik = MikroTikProvider(tmp_path, tmp_path / "generated")
        registry = RunnerRegistry()
        registry.register(MikroTikRestRunner)
        registry.register(_DirRecordingRunner, "terraform")
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError
        config_manager.get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider="proxmox"),
            SimpleNamespace(provider="mikrotik"),
        ]
        detector = DriftDetector(
            config_manager,
            registry,
            MagicMock(spec=EventManager),
            cast(Any, {"proxmox": bad, "mikrotik": mikrotik}),
        )
        _DirRecordingRunner.fail_for = {"proxmox"}
        with (
            patch.object(mikrotik, "rest_plan", return_value=MikroTikPlan({"x": TypeDiff("x")})),
            patch.object(Rest, "_load_resources", return_value=[]),
        ):
            results = detector.detect("lab")

        assert results["proxmox"]["parsed"] is False
        assert results["mikrotik"]["has_changes"] is False
        assert "parsed" not in results["mikrotik"]


@pytest.mark.unit
class TestOpenWrtDrift:
    """The openwrt provider's Ansible runner is the direct drift runner."""

    @staticmethod
    def _detector(provider: Any) -> tuple[DriftDetector, MagicMock]:
        from infrafoundry.core.runners import OpenWrtAnsibleRunner, RunnerRegistry

        registry = RunnerRegistry()
        registry.register(OpenWrtAnsibleRunner)
        registry.register(_StubTerraformRunner, "terraform")
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError
        config_manager.get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider="openwrt")
        ]
        events = MagicMock(spec=EventManager)
        _StubTerraformRunner.calls = []
        return DriftDetector(config_manager, registry, events, {"openwrt": provider}), events

    @pytest.mark.parametrize(("changed", "expected"), [(True, 1), (False, 0)])
    def test_out_of_band_change_is_drift_and_terraform_is_skipped(
        self, tmp_path: Any, changed: bool, expected: int
    ) -> None:
        import json
        import subprocess

        from infrafoundry.core.runners.openwrt_ansible_runner import OpenWrtAnsibleRunner
        from infrafoundry.providers.openwrt import OpenWrtProvider
        from infrafoundry.providers.openwrt.settings import OpenWrtSettings
        from tests.unit.core.runners.conftest import HealthyUcodeSsh

        resource = SimpleNamespace(
            name="printer",
            type="dhcp.host",
            provider="openwrt",
            config={"name": "printer", "mac": "02:00:00:00:00:0a", "ip": "192.0.2.50"},
        )
        output = json.dumps(
            {
                "plays": [
                    {
                        "tasks": [
                            {
                                "task": {"name": "infrafoundry|dhcp.host|printer"},
                                "hosts": {"openwrt": {"changed": changed, "diff": []}},
                            }
                        ]
                    }
                ]
            }
        )
        provider = OpenWrtProvider(tmp_path, tmp_path / "generated")
        detector, _events = self._detector(provider)
        completed = subprocess.CompletedProcess([], 0, output, "")
        with (
            patch.object(OpenWrtAnsibleRunner, "_load_resources", return_value=[resource]),
            patch(
                "infrafoundry.core.runners.openwrt_ansible_runner._run", return_value=completed
            ) as run,
            patch(
                "infrafoundry.providers.openwrt.load_settings",
                return_value=OpenWrtSettings(address="192.0.2.2"),
            ),
            patch(
                "infrafoundry.core.runners.openwrt_ansible_runner.shutil.which",
                return_value="/usr/bin/ansible-playbook",
            ),
            # Without this the ucode module probe waits on a real ssh connection.
            patch.object(OpenWrtProvider, "_ucode_ssh", return_value=HealthyUcodeSsh()),
        ):
            results = detector.detect("lab")

        assert results["openwrt"]["has_changes"] is bool(expected)
        assert results["openwrt"]["to_add"] == expected
        assert "--check" in run.call_args.args[0]
        assert _StubTerraformRunner.calls == []


class _ReachableProvider(_EnvProvider):
    """Provider stand-in with the transient ``reachability_endpoint`` hook (#1753)."""

    def reachability_endpoint(self, env_name: str) -> Any:
        from infrafoundry.core.transient import Endpoint

        return Endpoint("198.51.100.2", 22, 5.0)


@pytest.mark.unit
class TestTransientDrift:
    """An offline transient instance is skipped, not failed or reported in sync (#1753)."""

    def _detector(self, tmp_path: Any, transient_value: bool = True) -> tuple[DriftDetector, Any]:
        from infrafoundry.core.config.models import EnvironmentConfig

        providers = {
            "openwrt": _ReachableProvider("openwrt", tmp_path),
            "openwrt@travel-router": _ReachableProvider("openwrt@travel-router", tmp_path),
        }
        detector, events = _multi_detector(providers)
        settings = {
            "openwrt": {
                "primary": "office",
                "devices": {
                    "office": {"address": "192.0.2.1"},
                    "travel-router": {"address": "198.51.100.2", "transient": transient_value},
                },
            }
        }
        loader = cast(MagicMock, detector.config_manager.load_environment)
        loader.side_effect = None
        loader.return_value = EnvironmentConfig(name="lab", provider_settings=settings)
        return detector, events

    def test_offline_instance_is_marked_skipped(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from infrafoundry.core import transient

        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection timed out")
        detector, events = self._detector(tmp_path)

        results = detector.detect("lab")

        skipped = results["openwrt@travel-router"]
        assert skipped["skipped"] is True
        assert skipped["parsed"] is False
        assert skipped["has_changes"] is False
        assert "offline, not checked" in skipped["summary"]
        assert "skipped" not in results["openwrt"]
        assert _DirRecordingRunner.dirs == [tmp_path / "lab" / "terraform" / "openwrt"]
        emitted = [c.args[0] for c in events.emit_event.call_args_list]
        assert EventType.DRIFT_DETECTED not in emitted

    def test_strict_raises(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        from infrafoundry.core import transient
        from infrafoundry.core.transient import TransientOfflineError

        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection refused")
        detector, _ = self._detector(tmp_path)

        with pytest.raises(TransientOfflineError):
            detector.detect("lab", strict=True)

    def test_non_transient_is_never_probed(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from infrafoundry.core import transient

        probe = MagicMock(return_value="connection timed out")
        monkeypatch.setattr(transient, "probe_endpoint", probe)
        detector, _ = self._detector(tmp_path, transient_value=False)

        results = detector.detect("lab")

        probe.assert_not_called()
        assert "skipped" not in results["openwrt@travel-router"]


@pytest.mark.unit
class TestDriftDetectorProviderFilter:
    """``provider_filter`` limits drift detection to the named provider ids."""

    def _detector(self) -> tuple[DriftDetector, MagicMock]:
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError
        config_manager.get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider=name) for name in ("openwrt", "openwrt@office", "proxmox")
        ]
        providers: dict[str, Any] = {
            name: MagicMock() for name in ("openwrt", "openwrt@office", "proxmox")
        }
        detector = DriftDetector(
            config_manager, MagicMock(), MagicMock(spec=EventManager), cast(Any, providers)
        )
        check = MagicMock(
            return_value={
                "has_changes": False,
                "to_add": 0,
                "to_change": 0,
                "to_destroy": 0,
                "summary": "none",
                "raw_output": "",
            }
        )
        return detector, check

    def test_filter_checks_only_the_named_providers(self) -> None:
        detector, check = self._detector()
        with patch.object(detector, "_detect_provider", check):
            results = detector.detect("e", provider_filter=["openwrt@office"])
        assert list(results) == ["openwrt@office"]
        assert [c.args[2] for c in check.call_args_list] == ["openwrt@office"]

    def test_no_filter_checks_every_provider(self) -> None:
        detector, check = self._detector()
        with patch.object(detector, "_detect_provider", check):
            results = detector.detect("e")
        assert set(results) == {"openwrt", "openwrt@office", "proxmox"}

    def test_unknown_provider_raises(self) -> None:
        from infrafoundry.core.exceptions import ProviderFilterError

        detector, check = self._detector()
        with patch.object(detector, "_detect_provider", check), pytest.raises(ProviderFilterError):
            detector.detect("e", provider_filter=["openwrt@spare"])
        check.assert_not_called()


@pytest.mark.unit
class TestTransientDriftWithDeviceFilter:
    """``provider_filter`` composes with the transient offline probe (#1754)."""

    def _detector(self, tmp_path: Any) -> tuple[DriftDetector, Any]:
        return TestTransientDrift()._detector(tmp_path)

    def test_filter_selecting_an_offline_transient_is_skipped(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from infrafoundry.core import transient

        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection timed out")
        detector, _ = self._detector(tmp_path)

        results = detector.detect("lab", provider_filter=["openwrt@travel-router"])

        assert list(results) == ["openwrt@travel-router"]
        assert results["openwrt@travel-router"]["skipped"] is True
        assert _DirRecordingRunner.dirs == []

    def test_filter_with_strict_raises(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from infrafoundry.core import transient
        from infrafoundry.core.transient import TransientOfflineError

        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "connection refused")
        detector, _ = self._detector(tmp_path)

        with pytest.raises(TransientOfflineError):
            detector.detect("lab", strict=True, provider_filter=["openwrt@travel-router"])

    def test_filter_selecting_a_non_transient_is_never_probed(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from infrafoundry.core import transient

        probe = MagicMock(return_value="connection timed out")
        monkeypatch.setattr(transient, "probe_endpoint", probe)
        detector, _ = self._detector(tmp_path)

        results = detector.detect("lab", provider_filter=["openwrt"])

        assert list(results) == ["openwrt"]
        assert "skipped" not in results["openwrt"]
        probe.assert_not_called()


@pytest.mark.unit
class TestFailedChecksAreNotNoDrift:
    """A provider that could not be checked is recorded, never dropped (#2011)."""

    def test_unregistered_provider_is_recorded_as_not_checked(self, tmp_path: Any) -> None:
        registered = _EnvProvider("proxmox", tmp_path)
        detector, _ = _multi_detector({"proxmox": registered})
        cast(MagicMock, detector.config_manager).get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider="proxmox"),
            SimpleNamespace(provider="ghost"),
        ]

        results = detector.detect("lab")

        assert results["ghost"]["has_changes"] is False
        assert results["ghost"]["parsed"] is False
        assert results["ghost"]["to_add"] == 0
        assert "not registered" in results["ghost"]["summary"]
        assert "skipped" not in results["ghost"]

    def test_completed_event_lists_the_providers_not_checked(self, tmp_path: Any) -> None:
        bad = _EnvProvider("proxmox", tmp_path)
        good = _EnvProvider("other", tmp_path)
        detector, events = _multi_detector({"proxmox": bad, "other": good})
        _DirRecordingRunner.fail_for = {"proxmox"}

        detector.detect("lab")

        completed = [
            c
            for c in events.emit_event.call_args_list
            if c.args[0] == EventType.DRIFT_CHECK_COMPLETED
        ]
        payload = completed[-1].args[2]
        assert payload["not_checked"] == ["proxmox"]
        assert payload["drift_detected"] is False
        assert set(payload["results"]) == {"proxmox", "other"}

    def test_runner_that_cannot_detect_drift_is_not_checked(self, tmp_path: Any) -> None:
        provider = _EnvProvider("proxmox", tmp_path)
        detector, events = _multi_detector({"proxmox": provider})

        with patch.object(DriftDetector, "_detect_provider", return_value=None):
            results = detector.detect("lab")

        assert results["proxmox"]["parsed"] is False
        assert "not checked" in results["proxmox"]["summary"]
        completed = [
            c
            for c in events.emit_event.call_args_list
            if c.args[0] == EventType.DRIFT_CHECK_COMPLETED
        ]
        assert completed[-1].args[2]["not_checked"] == ["proxmox"]

    def test_offline_skipped_is_not_a_failed_check(self) -> None:
        from infrafoundry.core.result_types import drift_check_failed

        assert drift_check_failed({"has_changes": False, "parsed": False}) is True
        assert drift_check_failed({"has_changes": False, "parsed": False, "skipped": True}) is False
        assert drift_check_failed({"has_changes": False}) is False
        assert drift_check_failed({"has_changes": True, "parsed": False}) is False


class _WrongParseMixin:
    """Parser that wrongly reports no drift for whatever plan it is given."""

    def parse_plan_for_drift(self, plan_result: Any) -> Any:
        return {"has_changes": False, "summary": "none"}


class _FailingTerraformRunner(_WrongParseMixin, _StubTerraformRunner):
    """Terraform stub whose plan fails, or is skipped, with a parser that ignores it."""

    outcome: ClassVar[dict[str, Any]] = {"success": False, "error": "boom"}

    def plan(self, provider: Any, **kwargs: Any) -> Any:
        return dict(type(self).outcome)


def _mikrotik_stub_detector(
    outcome: dict[str, Any], tmp_path: Any
) -> tuple[DriftDetector, _EnvProvider]:
    from infrafoundry.core.runners import MikroTikRestRunner, RunnerRegistry

    class _Direct(_WrongParseMixin, MikroTikRestRunner):
        def plan(self, provider: Any, **kwargs: Any) -> Any:
            return dict(outcome)

    class _Provider(_EnvProvider):
        def generate_mikrotik_rest(self) -> None:  # marks the provider as direct-capable
            return None

    registry = RunnerRegistry()
    registry.register(_Direct)
    registry.register(_StubTerraformRunner, "terraform")
    config_manager = MagicMock()
    config_manager.load_environment.side_effect = FileNotFoundError
    config_manager.get_all_resources_all_providers.return_value = [SimpleNamespace(provider="edge")]
    provider = _Provider("edge", tmp_path)
    detector = DriftDetector(
        config_manager, registry, MagicMock(spec=EventManager), {"edge": cast(Any, provider)}
    )
    return detector, provider


@pytest.mark.unit
class TestPlanFailureIsEnforcedCentrally:
    """A failed plan is not-checked whatever the runner's parser says (#2011)."""

    def test_terraform_path_failed_plan_is_not_checked(self, tmp_path: Any) -> None:
        from infrafoundry.core.result_types import drift_check_failed

        registry_provider = _EnvProvider("proxmox", tmp_path)
        detector, _ = _multi_detector({"proxmox": registry_provider})
        detector.runner_registry.register(_FailingTerraformRunner, "terraform")
        _FailingTerraformRunner.outcome = {"success": False, "error": "boom", "output": "x"}

        results = detector.detect("lab")

        assert drift_check_failed(results["proxmox"])
        assert results["proxmox"]["summary"] == "boom"
        assert results["proxmox"]["raw_output"] == "x"

    def test_terraform_path_skipped_plan_stays_a_success(self, tmp_path: Any) -> None:
        from infrafoundry.core.result_types import drift_check_failed

        detector, _ = _multi_detector({"proxmox": _EnvProvider("proxmox", tmp_path)})
        detector.runner_registry.register(_FailingTerraformRunner, "terraform")
        _FailingTerraformRunner.outcome = {"success": True, "skipped": True}

        results = detector.detect("lab")

        assert not drift_check_failed(results["proxmox"])
        assert results["proxmox"]["has_changes"] is False

    def test_direct_path_failed_plan_is_not_checked(self, tmp_path: Any) -> None:
        from infrafoundry.core.result_types import drift_check_failed

        detector, _ = _mikrotik_stub_detector({"success": False, "error": "boom"}, tmp_path)

        results = detector.detect("lab")

        assert drift_check_failed(results["edge"])
        assert results["edge"]["summary"] == "boom"

    def test_direct_path_skipped_plan_stays_a_success(self, tmp_path: Any) -> None:
        from infrafoundry.core.result_types import drift_check_failed

        detector, _ = _mikrotik_stub_detector({"success": True, "skipped": True}, tmp_path)

        results = detector.detect("lab")

        assert not drift_check_failed(results["edge"])


def _info(**fields: Any) -> Any:
    base: dict[str, Any] = {"has_changes": False, "summary": "No changes"}
    return {**base, **fields}


@pytest.mark.unit
class TestMergeDrift:
    """Several direct runners of one provider are merged into one result (#2103)."""

    def test_one_result_is_returned_unchanged(self) -> None:
        from infrafoundry.core.drift_detector import _merge_drift

        info = _info(has_changes=True, summary="1 to add", to_add=1)
        assert _merge_drift([info]) is info

    def test_counts_are_added_and_summaries_of_changed_runners_joined(self) -> None:
        from infrafoundry.core.drift_detector import _merge_drift

        merged = _merge_drift(
            [
                _info(has_changes=True, summary="add link 1", to_add=1),
                _info(),
                _info(has_changes=True, summary="update job a", to_change=2, to_destroy=1),
            ]
        )

        assert merged["has_changes"] is True
        assert merged["summary"] == "add link 1 | update job a"
        assert (merged["to_add"], merged["to_change"], merged["to_destroy"]) == (1, 2, 1)
        assert "parsed" not in merged

    def test_no_changes_anywhere(self) -> None:
        from infrafoundry.core.drift_detector import _merge_drift

        merged = _merge_drift([_info(), _info()])

        assert merged["has_changes"] is False
        assert merged["summary"] == "No changes"

    def test_a_failed_runner_marks_the_result_unparsed_and_keeps_the_others_changes(self) -> None:
        from infrafoundry.core.drift_detector import _merge_drift

        merged = _merge_drift(
            [
                _info(has_changes=True, summary="update job a", to_change=1),
                _info(summary="plan failed", parsed=False),
            ]
        )

        assert merged["has_changes"] is True
        assert merged["parsed"] is False
        assert merged["to_change"] == 1

    def test_only_failures_stay_a_failed_check(self) -> None:
        from infrafoundry.core.drift_detector import _merge_drift
        from infrafoundry.core.result_types import drift_check_failed

        merged = _merge_drift([_info(), _info(summary="plan failed", parsed=False)])

        assert drift_check_failed(merged)
        assert merged["summary"] == "plan failed"


@pytest.mark.unit
class TestProxmoxBackupDrift:
    """Backup drift is reported although the corosync runner comes first."""

    def _detector(self, tmp_path: Any) -> tuple[DriftDetector, Any]:
        from infrafoundry.core.runners import (
            ProxmoxBackupRunner,
            ProxmoxCorosyncRunner,
            RunnerRegistry,
        )
        from infrafoundry.providers.proxmox import ProxmoxProvider

        provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
        registry = RunnerRegistry()
        registry.register(ProxmoxCorosyncRunner)
        registry.register(_StubTerraformRunner, "terraform")
        registry.register(ProxmoxBackupRunner)
        config_manager = MagicMock()
        config_manager.load_environment.side_effect = FileNotFoundError
        config_manager.get_all_resources_all_providers.return_value = [
            SimpleNamespace(provider="proxmox")
        ]
        detector = DriftDetector(
            config_manager, registry, MagicMock(spec=EventManager), {"proxmox": provider}
        )
        _StubTerraformRunner.calls = []
        return detector, provider

    def _plan(self) -> Any:
        from infrafoundry.providers.proxmox.backup.plan import BackupPlan, ExcludeChange

        return BackupPlan(excludes=[ExcludeChange("job-a", add=(101,))])

    def test_hand_edited_job_is_drift_and_terraform_is_skipped(self, tmp_path: Any) -> None:
        from infrafoundry.core.provider import ResourceConfig
        from infrafoundry.core.runners import ProxmoxBackupRunner, ProxmoxCorosyncRunner
        from infrafoundry.providers.proxmox import ProxmoxProvider

        detector, _provider = self._detector(tmp_path)
        guest = ResourceConfig(name="app-server", type="vm", provider="proxmox", config={})
        with (
            patch.object(ProxmoxCorosyncRunner, "_load_resources", return_value=[]),
            patch.object(ProxmoxBackupRunner, "_load_resources", return_value=[guest]),
            patch.object(ProxmoxProvider, "backup_plan", return_value=self._plan()) as plan,
        ):
            results = detector.detect("lab")

        assert results["proxmox"]["has_changes"] is True
        assert results["proxmox"]["to_change"] == 1
        assert "job-a" in results["proxmox"]["summary"]
        assert plan.call_args.kwargs["add_only"] is True
        assert _StubTerraformRunner.calls == []

    def test_a_failed_runner_marks_the_check_unparsed(self, tmp_path: Any) -> None:
        from infrafoundry.core.provider import ResourceConfig
        from infrafoundry.core.runners import ProxmoxBackupRunner, ProxmoxCorosyncRunner
        from infrafoundry.providers.proxmox import ProxmoxProvider

        detector, _provider = self._detector(tmp_path)
        guest = ResourceConfig(name="app-server", type="vm", provider="proxmox", config={})
        with (
            patch.object(ProxmoxCorosyncRunner, "_load_resources", side_effect=RuntimeError("x")),
            patch.object(ProxmoxBackupRunner, "_load_resources", return_value=[guest]),
            patch.object(ProxmoxProvider, "backup_plan", return_value=self._plan()),
        ):
            results = detector.detect("lab")

        assert results["proxmox"]["has_changes"] is True
        assert results["proxmox"]["parsed"] is False
