"""Drift detection reads the firewall through the API and never writes (#2029).

Real runner, real provider, real component managers and services. Only the HTTP client
is replaced by a fake firewall that fails every write; no box is contacted.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.config.models import DriftRemediationConfig
from infrafoundry.core.drift_detector import DriftDetector
from infrafoundry.core.drift_remediation import DriftRemediator
from infrafoundry.core.events import EventManager
from infrafoundry.core.managed_set import build_managed_resources
from infrafoundry.core.protocols import DriftDetectable, Plannable
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.result_types import drift_check_failed
from infrafoundry.core.runners import OPNsenseDirectRunner, RunnerRegistry
from infrafoundry.core.runners.opnsense_direct_runner import _diff_counts
from infrafoundry.core.runners.terraform_runner import TerraformRunner
from infrafoundry.core.state import ResourceState, StateManager
from infrafoundry.providers.opnsense import OPNsenseProvider
from infrafoundry.providers.opnsense.services.base import BaseService

_READ_POST_PREFIXES = ("search", "get")


class FakeFirewall:
    """In-memory firewall client: reads are answered, any other call is recorded and refused."""

    base_url = "https://fw-prod.example.com"

    def __init__(self, rows: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.rows = rows or {}
        self.reads: list[str] = []
        self.writes: list[str] = []
        self.version_error: Exception | None = None
        self.request_error: Exception | None = None
        self.firmware_status: dict[str, Any] = {"status": "none", "all_packages": {}}

    def detect_version(self) -> str:
        if self.version_error is not None:
            raise self.version_error
        return "26.1.6_2"

    def request(
        self,
        method: str,
        endpoint: str,
        data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        del data, params
        if self.request_error is not None:
            raise self.request_error
        command = endpoint.split("/")[2].lower()
        is_read = method.upper() == "GET" or command.startswith(_READ_POST_PREFIXES)
        if not is_read:
            self.writes.append(f"{method} {endpoint}")
            raise AssertionError(f"write call during a read-only drift check: {method} {endpoint}")
        self.reads.append(f"{method} {endpoint}")
        if endpoint == "core/firmware/status":
            return self.firmware_status
        if endpoint == "core/firmware/info":
            return {"package": [], "plugin": []}
        if endpoint == "core/firmware/get":
            return {"firmware": {}}
        return {"rows": self.rows.get(endpoint, [])}


def _install(monkeypatch: pytest.MonkeyPatch, firewalls: dict[str, FakeFirewall]) -> None:
    """Route every client the OPNsense services build to the fake of its provider id."""

    def client_from_environment(
        env_name: str, provider_name: str, config_dir: Path, **kwargs: Any
    ) -> FakeFirewall:
        del env_name, config_dir, kwargs
        return firewalls[provider_name]

    monkeypatch.setattr(
        BaseService, "client_from_environment", staticmethod(client_from_environment)
    )


def _provider(tmp_path: Path, firewall: str | None = None) -> OPNsenseProvider:
    provider = OPNsenseProvider(tmp_path, tmp_path / "generated", firewall=firewall)
    provider.set_environment("lab")
    return provider


def _vlan(name: str = "v10", tag: int = 10, provider: str = "opnsense") -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="interfaces.vlans",
        provider=provider,
        config={"device": "igc0", "tag": tag, "priority": 0, "description": name},
    )


def _tree(path: Path) -> set[str]:
    return {str(p.relative_to(path)) for p in path.rglob("*")}


def _plan(
    runner: OPNsenseDirectRunner,
    provider: OPNsenseProvider,
    resources: list[ResourceConfig],
    **kwargs: Any,
) -> Any:
    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
        return runner.plan(provider, add_only=True, read_only=True, env_name="lab", **kwargs)


def test_runner_is_drift_detectable() -> None:
    runner = OPNsenseDirectRunner()
    assert isinstance(runner, DriftDetectable)
    assert isinstance(runner, Plannable)


def test_missing_declared_vlan_is_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fw = FakeFirewall()
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()

    plan = _plan(runner, _provider(tmp_path), [_vlan()])
    info = runner.parse_plan_for_drift(plan)

    assert info["has_changes"] is True
    assert (info["to_add"], info["to_change"], info["to_destroy"]) == (1, 0, 0)
    assert fw.writes == []


def test_different_declared_vlan_is_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    live = {
        "uuid": "u-1",
        "tag": "10",
        "if": "igc0",
        "pcp": "0",
        "descr": "changed by hand",
    }
    fw = FakeFirewall({"interfaces/vlan_settings/searchItem": [live]})
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()

    info = runner.parse_plan_for_drift(_plan(runner, _provider(tmp_path), [_vlan()]))

    assert info["has_changes"] is True
    assert (info["to_add"], info["to_change"], info["to_destroy"]) == (0, 1, 0)


def test_matching_firewall_is_no_drift_and_undeclared_live_vlan_is_not_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [
        {"uuid": "u-1", "tag": "10", "if": "igc0", "pcp": "0", "descr": "v10"},
        {"uuid": "u-2", "tag": "99", "if": "igc0", "pcp": "0", "descr": "by hand"},
    ]
    fw = FakeFirewall({"interfaces/vlan_settings/searchItem": rows})
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()

    info = runner.parse_plan_for_drift(_plan(runner, _provider(tmp_path), [_vlan()]))

    assert info["has_changes"] is False
    assert info.get("parsed") is not False
    assert info["to_destroy"] == 0


def test_managed_object_removed_from_yaml_is_not_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan is add-only, so a managed object the YAML dropped is not reported."""
    rows = [{"uuid": "u-2", "tag": "99", "if": "igc0", "pcp": "0", "descr": "dropped"}]
    fw = FakeFirewall({"interfaces/vlan_settings/searchItem": rows})
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()
    managed = build_managed_resources(
        [
            SimpleNamespace(
                resource_type="interfaces.vlans",
                name="old",
                config=_vlan("old", 99).config | {"name": "old"},
            )
        ],
        "opnsense",
    )

    plan = _plan(runner, _provider(tmp_path), [], managed_resources=managed)

    assert runner.parse_plan_for_drift(plan)["has_changes"] is False


@pytest.mark.parametrize(
    "error",
    [ConnectionError("unreachable"), TimeoutError("timed out")],
)
def test_unreachable_firewall_is_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    fw = FakeFirewall()
    fw.request_error = error
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()

    plan = _plan(runner, _provider(tmp_path), [_vlan()])
    info = runner.parse_plan_for_drift(plan)

    assert plan["success"] is False
    assert info["has_changes"] is False
    assert drift_check_failed(info)


def test_a_failing_component_fails_the_whole_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One component that cannot be planned makes the check fail, not report the rest."""
    _install(monkeypatch, {"opnsense": FakeFirewall()})
    runner = OPNsenseDirectRunner()
    resources = [
        _vlan(),
        ResourceConfig(
            name="a",
            type="firewall.aliases",
            provider="opnsense",
            config={"type": "host", "content": ["192.0.2.1"]},
        ),
    ]
    with patch(
        "infrafoundry.providers.opnsense.components.alias.AliasService.search",
        side_effect=ConnectionError("boom"),
    ):
        plan = _plan(runner, _provider(tmp_path), resources)

    assert drift_check_failed(runner.parse_plan_for_drift(plan))


def test_check_reads_only_and_leaves_no_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rule that is missing, a firmware update and a Kea subnet plan with every write refused.

    Applying these creates the infrafoundry category, enables the Kea service and starts a
    firmware check job. A plan must do none of it, write no file and fire no hook.
    """
    fw = FakeFirewall()
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()
    provider = _provider(tmp_path)
    before = _tree(tmp_path)
    resources = [
        _vlan(),
        ResourceConfig(
            name="allow-dns",
            type="firewall.rules",
            provider="opnsense",
            config={
                "interface": "lan",
                "action": "pass",
                "protocol": "udp",
                "destination_port": "53",
                "description": "allow dns",
            },
        ),
        ResourceConfig(
            name="firmware",
            type="system.firmware",
            provider="opnsense",
            config={"update": True, "plugins": ["os-example"]},
        ),
        ResourceConfig(
            name="lan4",
            type="kea.dhcp4.subnets",
            provider="opnsense",
            config={"subnet": "192.0.2.0/24", "interface": "lan"},
        ),
    ]
    hooks = MagicMock()
    with (
        patch.object(provider, "get_finalization_hooks", hooks),
        patch.object(OPNsenseDirectRunner, "_fire_finalization_hooks", hooks),
        patch.object(OPNsenseDirectRunner, "_fire_post_apply_hook", hooks),
    ):
        plan = _plan(runner, provider, resources)

    assert plan["success"] is True, plan.get("error")
    info = runner.parse_plan_for_drift(plan)
    assert info["to_add"] >= 3
    assert fw.writes == []
    assert "POST core/firmware/check" not in fw.reads
    assert "GET core/firmware/status" in fw.reads
    assert not any("category" in r.lower() for r in fw.reads)
    assert _tree(tmp_path) == before
    hooks.assert_not_called()


def test_a_write_would_fail_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard is real: the same fake refuses a write, so a write cannot pass unnoticed."""
    fw = FakeFirewall()
    with pytest.raises(AssertionError, match="read-only drift check"):
        fw.request("POST", "interfaces/vlan_settings/addItem")
    assert fw.writes == ["POST interfaces/vlan_settings/addItem"]


class _NoTerraformRunner(TerraformRunner):
    """Terraform runner that fails the test when drift detection falls back to it."""

    def plan(self, provider: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"{provider.name} was planned through Terraform")


def _detector(
    providers: dict[str, OPNsenseProvider], state: StateManager | None = None
) -> DriftDetector:
    registry = RunnerRegistry()
    registry.register(OPNsenseDirectRunner)
    registry.register(_NoTerraformRunner, "terraform")
    config_manager = MagicMock()
    config_manager.load_environment.side_effect = FileNotFoundError
    config_manager.get_all_resources_all_providers.return_value = [
        SimpleNamespace(provider=name) for name in providers
    ]
    return DriftDetector(
        config_manager,
        registry,
        MagicMock(spec=EventManager),
        providers,  # type: ignore[arg-type]
        state,
    )


def test_each_firewall_is_checked_and_reported_under_its_own_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean = {
        "interfaces/vlan_settings/searchItem": [
            {"uuid": "u-1", "tag": "10", "if": "igc0", "pcp": "0", "descr": "v10"}
        ]
    }
    fws = {"opnsense": FakeFirewall(clean), "opnsense@fw-b": FakeFirewall()}
    _install(monkeypatch, fws)
    providers = {
        "opnsense": _provider(tmp_path),
        "opnsense@fw-b": _provider(tmp_path, "fw-b"),
    }
    detector = _detector(providers)

    def load(provider: Any) -> list[ResourceConfig]:
        return [_vlan(provider=provider.name)]

    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", side_effect=load):
        results = detector.detect("lab")

    assert set(results) == {"opnsense", "opnsense@fw-b"}
    assert results["opnsense"]["has_changes"] is False
    assert results["opnsense@fw-b"]["has_changes"] is True
    assert results["opnsense@fw-b"]["to_add"] == 1
    assert all(fw.writes == [] for fw in fws.values())


def test_one_unreachable_firewall_does_not_hide_the_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    down = FakeFirewall()
    down.request_error = ConnectionError("unreachable")
    fws = {"opnsense": FakeFirewall(), "opnsense@fw-b": down}
    _install(monkeypatch, fws)
    providers = {"opnsense": _provider(tmp_path), "opnsense@fw-b": _provider(tmp_path, "fw-b")}
    detector = _detector(providers)

    def load(provider: Any) -> list[ResourceConfig]:
        return [_vlan(provider=provider.name)]

    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", side_effect=load):
        results = detector.detect("lab")

    assert results["opnsense"]["has_changes"] is True
    assert drift_check_failed(results["opnsense@fw-b"])


def test_detector_passes_the_managed_rows_of_each_firewall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, {"opnsense@fw-b": FakeFirewall()})
    state = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
    state.initialize()
    deployment = state.create_deployment("lab", "apply")
    state.track_resource(
        deployment_id=deployment,
        environment="lab",
        provider="opnsense@fw-b",
        resource_type="interfaces.vlans",
        name="v10",
        state=ResourceState.ACTIVE,
        config=_vlan().config,
    )
    detector = _detector({"opnsense@fw-b": _provider(tmp_path, "fw-b")}, state)

    with (
        patch.object(
            OPNsenseDirectRunner,
            "_load_provider_resources",
            return_value=[_vlan(provider="opnsense@fw-b")],
        ),
        patch.object(
            OPNsenseDirectRunner, "plan", autospec=True, wraps=OPNsenseDirectRunner.plan
        ) as plan,
    ):
        detector.detect("lab")

    managed = plan.call_args.kwargs["managed_resources"]
    assert [r.name for r in managed["interfaces.vlans"]] == ["v10"]
    assert plan.call_args.kwargs["add_only"] is True
    assert plan.call_args.kwargs["read_only"] is True


class _Diff:
    def __init__(self, adds: int, updates: int, deletes: int, empty: bool | None = None) -> None:
        self.adds = [object()] * adds
        self.updates = [object()] * updates
        self.deletes = [object()] * deletes
        self.is_empty = not (adds or updates or deletes) if empty is None else empty


def test_counts_follow_the_diff() -> None:
    assert _diff_counts(_Diff(2, 1, 3)) == {"create": 2, "update": 1, "delete": 3}


def test_a_diff_with_changes_but_no_counts_is_one_update() -> None:
    """A manager whose ``is_empty`` counts something else still never reads as no drift."""
    assert _diff_counts(_Diff(0, 0, 0, empty=False)) == {"create": 0, "update": 1, "delete": 0}


def test_remediation_applies_only_drifted_firewalls_add_only_and_counts_their_sum(
    tmp_path: Path,
) -> None:
    """The ``--max-*`` limits see the changes of every drifted firewall, summed."""
    detector = MagicMock()
    detector.detect.return_value = {
        "opnsense": {"has_changes": False, "to_add": 0, "to_change": 0, "to_destroy": 0},
        "opnsense@fw-b": {"has_changes": True, "to_add": 2, "to_change": 1, "to_destroy": 0},
        "opnsense@fw-c": {"has_changes": True, "to_add": 1, "to_change": 0, "to_destroy": 0},
    }
    apply_fn = MagicMock(return_value={"success": True})
    remediator = DriftRemediator(detector, MagicMock(spec=EventManager), tmp_path / "history")

    within = remediator.remediate(
        "lab",
        DriftRemediationConfig(enabled=True, auto_apply_threshold=4, max_to_add=3, max_to_change=1),
        apply_fn,
    )

    assert within["auto_applied"] is True
    assert within["drift_info"]["to_add"] == 3
    kwargs = apply_fn.call_args.kwargs
    assert kwargs["provider_filter"] == ["opnsense@fw-b", "opnsense@fw-c"]
    assert kwargs["add_only"] is True

    apply_fn.reset_mock()
    over = remediator.remediate(
        "lab", DriftRemediationConfig(enabled=True, auto_apply_threshold=4, max_to_add=2), apply_fn
    )
    assert over["auto_applied"] is False
    apply_fn.assert_not_called()


def _firmware(update: bool = True, plugins: list[str] | None = None) -> ResourceConfig:
    return ResourceConfig(
        name="firmware",
        type="system.firmware",
        provider="opnsense",
        config={"update": update, "plugins": plugins or []},
    )


@pytest.mark.parametrize(
    ("status", "needle"),
    [
        ({"status": "none"}, "no check data cached"),
        ({"status": "error", "status_msg": "mirror down"}, "mirror down"),
    ],
)
def test_unusable_cached_firmware_status_is_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: dict[str, Any], needle: str
) -> None:
    """``update: true`` with no usable cached check is not checked, never no drift (#2029)."""
    fw = FakeFirewall()
    fw.firmware_status = status
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()

    plan = _plan(runner, _provider(tmp_path), [_firmware()])
    info = runner.parse_plan_for_drift(plan)

    assert plan["success"] is False
    assert drift_check_failed(info)
    assert needle in info["summary"]
    assert "infra plan" in info["summary"]
    assert fw.writes == []


def test_cached_firmware_status_without_an_update_is_no_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cached "no update" answers the question, however old the check is."""
    fw = FakeFirewall()
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()

    info = runner.parse_plan_for_drift(_plan(runner, _provider(tmp_path), [_firmware()]))

    assert info["has_changes"] is False
    assert info.get("parsed") is not False


def test_type_deferred_until_the_firmware_update_is_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fw = FakeFirewall()
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()
    provider = _provider(tmp_path)

    def support(env_name: str, types: list[str]) -> dict[str, list[str]]:
        errors = (
            ["interfaces.vlans is not served by this version"]
            if "interfaces.vlans" in types
            else []
        )
        return {"errors": errors, "warnings": []}

    with patch.object(provider, "check_endpoint_support", side_effect=support):
        plan = _plan(runner, provider, [_firmware(), _vlan()])
    info = runner.parse_plan_for_drift(plan)

    assert drift_check_failed(info)
    assert "not checked" in info["summary"]
    assert "interfaces.vlans" in info["summary"]
    assert "firmware update" in info["summary"]


def test_unchecked_firmware_makes_the_command_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    from infrafoundry.cli.main import main
    from infrafoundry.core.orchestrator import Orchestrator

    fw = FakeFirewall()
    fw.firmware_status = {"status": "none"}
    _install(monkeypatch, {"opnsense": fw})
    detector = _detector({"opnsense": _provider(tmp_path)})
    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[_firmware()]):
        results = detector.detect("lab")
    orchestrator = MagicMock(spec=Orchestrator)
    orchestrator.detect_drift.return_value = results

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator):
        result = CliRunner().invoke(main, ["infra", "drift", "detect", "--env", "lab"])

    assert result.exit_code == 1
    assert "opnsense: not checked" in result.output
    assert "No drift detected" not in result.output


class _UpdateSpies:
    """Replaces every firmware call that checks, updates or waits, and records it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from infrafoundry.providers.opnsense.services import system_firmware as svc

        self.calls: list[str] = []
        pending = svc.PendingUpdate("26.1.5", "26.1.6", reboot=False)

        def spy(name: str, result: Any = None) -> Any:
            def call(*args: Any, **kwargs: Any) -> Any:
                self.calls.append(name)
                return result

            return call

        cls = svc.SystemFirmwareService
        monkeypatch.setattr(cls, "check_for_updates", spy("check", {"status": "update"}))
        monkeypatch.setattr(cls, "status_problem", lambda self, status: None)
        monkeypatch.setattr(cls, "pending_update", lambda self, status: pending)
        monkeypatch.setattr(cls, "start_update", spy("start_update", {}))
        monkeypatch.setattr(cls, "wait_for_update", spy("wait_for_update"))


def _apply(
    runner: OPNsenseDirectRunner,
    provider: OPNsenseProvider,
    resources: list[ResourceConfig],
    **kw: Any,
) -> Any:
    with (
        patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources),
        patch.object(OPNsenseDirectRunner, "_fire_finalization_hooks"),
        patch.object(OPNsenseDirectRunner, "_fire_post_apply_hook"),
    ):
        return runner.apply(provider, env_name="lab", **kw)


class _WritableFirewall(FakeFirewall):
    """A firewall that accepts writes, for the apply path."""

    def request(self, method: str, endpoint: str, data: Any = None, params: Any = None) -> Any:
        if method.upper() != "GET" and not endpoint.split("/")[2].lower().startswith("search"):
            self.writes.append(f"{method} {endpoint}")
            return {"result": "saved", "status": "ok"}
        return super().request(method, endpoint, data, params)


def test_remediation_never_checks_or_updates_firmware_and_still_installs_plugins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fw = _WritableFirewall()
    _install(monkeypatch, {"opnsense": fw})
    spies = _UpdateSpies(monkeypatch)
    installed: list[str] = []
    from infrafoundry.providers.opnsense.services.system_firmware import SystemFirmwareService

    def install_plugin(self: Any, name: str) -> dict[str, Any]:
        installed.append(name)
        return {}

    monkeypatch.setattr(SystemFirmwareService, "install_plugin", install_plugin)
    runner = OPNsenseDirectRunner()

    result = _apply(
        runner, _provider(tmp_path), [_firmware(plugins=["os-example"])], skip_firmware_update=True
    )

    assert result["success"] is True, result.get("error")
    assert spies.calls == []
    assert installed == ["os-example"]
    assert "core/firmware/check" not in " ".join(fw.writes)
    assert "core/firmware/update" not in " ".join(fw.writes)
    assert "skipped in this run" in capsys.readouterr().out


def test_a_normal_apply_still_updates_the_firmware(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, {"opnsense": _WritableFirewall()})
    spies = _UpdateSpies(monkeypatch)
    runner = OPNsenseDirectRunner()

    result = _apply(runner, _provider(tmp_path), [_firmware()])

    assert result["success"] is True, result.get("error")
    assert spies.calls == ["check", "start_update", "wait_for_update"]


def test_add_only_apply_still_updates_the_firmware(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, {"opnsense": _WritableFirewall()})
    spies = _UpdateSpies(monkeypatch)

    result = _apply(OPNsenseDirectRunner(), _provider(tmp_path), [_firmware()], add_only=True)

    assert result["success"] is True, result.get("error")
    assert "start_update" in spies.calls


def test_remediation_plan_does_not_check_or_plan_the_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fw = FakeFirewall()
    _install(monkeypatch, {"opnsense": fw})
    spies = _UpdateSpies(monkeypatch)
    runner = OPNsenseDirectRunner()

    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=[_firmware()]):
        plan = runner.plan(
            _provider(tmp_path), add_only=True, skip_firmware_update=True, env_name="lab"
        )

    assert plan["success"] is True
    assert spies.calls == []
    assert "GET core/firmware/status" not in fw.reads


def test_remediation_fails_a_type_the_box_cannot_serve_instead_of_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, {"opnsense": FakeFirewall()})
    spies = _UpdateSpies(monkeypatch)
    provider = _provider(tmp_path)

    def support(env_name: str, types: list[str]) -> dict[str, list[str]]:
        errors = (
            ["interfaces.vlans is not served by this version"]
            if "interfaces.vlans" in types
            else []
        )
        return {"errors": errors, "warnings": []}

    with (
        patch.object(provider, "check_endpoint_support", side_effect=support),
        patch.object(
            OPNsenseDirectRunner, "_load_provider_resources", return_value=[_firmware(), _vlan()]
        ),
    ):
        plan = OPNsenseDirectRunner().plan(
            provider, add_only=True, skip_firmware_update=True, env_name="lab"
        )

    assert plan["success"] is False
    assert "interfaces.vlans" in plan["error"]
    assert spies.calls == []


def _assigned_vlan_rows() -> dict[str, list[dict[str, Any]]]:
    row = {
        "uuid": "u-1",
        "tag": "10",
        "if": "igc0",
        "pcp": "0",
        "descr": "v10",
        "vlanif": "vlan01.10 [STAFF]",
    }
    return {"interfaces/vlan_settings/searchItem": [row]}


def test_assigned_vlan_with_another_device_name_fails_the_check_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan fails with a clear message instead of reporting a change (#2129)."""
    fw = FakeFirewall(_assigned_vlan_rows())
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()
    vlan = _vlan()
    vlan.config["device_name"] = "vlan01.99"

    plan = _plan(runner, _provider(tmp_path), [vlan])
    info = runner.parse_plan_for_drift(plan)

    assert plan["success"] is False
    assert "vlan01.10" in str(plan) and "vlan01.99" in str(plan)
    assert info["has_changes"] is False
    assert fw.writes == []


def test_unassigned_vlan_with_another_device_name_is_one_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = _assigned_vlan_rows()
    rows["interfaces/vlan_settings/searchItem"][0]["vlanif"] = "vlan03"
    fw = FakeFirewall(rows)
    _install(monkeypatch, {"opnsense": fw})
    runner = OPNsenseDirectRunner()
    vlan = _vlan()
    vlan.config["device_name"] = "vlan01.10"

    info = runner.parse_plan_for_drift(_plan(runner, _provider(tmp_path), [vlan]))

    assert (info["to_add"], info["to_change"], info["to_destroy"]) == (0, 1, 0)
