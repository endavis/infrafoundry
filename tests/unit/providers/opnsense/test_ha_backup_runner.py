"""The direct runner leaves the types an HA primary's config sync owns alone (#2152).

Real runner, real managers and diff engines, a real SQLite state database. Only the OPNsense
services are mocked; no box is contacted.
"""

from __future__ import annotations

from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from infrafoundry.core.deployment_executor import DeploymentExecutor
from infrafoundry.core.managed_set import build_managed_resources
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner
from infrafoundry.core.state import ResourceState, StateManager
from infrafoundry.providers.opnsense.components._managed import keep_unmanaged_marked
from infrafoundry.providers.opnsense.components.cron_jobs import CronJobsManager
from infrafoundry.providers.opnsense.components.firewall_rule import FirewallRuleManager
from infrafoundry.providers.opnsense.components.nat_rule import NATRuleManager
from infrafoundry.providers.opnsense.components.unbound_forward import UnboundForwardManager
from infrafoundry.providers.opnsense.services import cron_jobs as cron_service
from infrafoundry.providers.opnsense.services import firewall_rule as rule_service
from infrafoundry.providers.opnsense.services import nat_rule as nat_service
from infrafoundry.providers.opnsense.services import unbound_forward as forward_service

FORWARD_SERVICE = "infrafoundry.providers.opnsense.components.unbound_forward.UnboundForwardService"
RULE_SERVICE = "infrafoundry.providers.opnsense.components.firewall_rule.FirewallRuleService"
NAT_SERVICE = "infrafoundry.providers.opnsense.components.nat_rule.NATRuleService"
CRON_SERVICE = "infrafoundry.providers.opnsense.components.cron_jobs.CronJobsService"
FORWARDS = "unbound.forwards"
RULES = "firewall.rules"
SKIP_LINE = "skipped, config sync from fw-a owns: unbound.forwards"

SYNCED: dict[str, Any] = {"primary": "fw-a", "synced": {FORWARDS: "dnsresolver"}, "unknown": []}
UNKNOWN: dict[str, Any] = {"primary": "fw-a", "synced": {}, "unknown": [FORWARDS]}


def _forward_config(domain: str) -> dict[str, Any]:
    return {"type": "dot", "domain": domain, "server": "1.1.1.1", "port": 853}


def _forward_live(uuid: str, domain: str) -> forward_service.LiveUnboundForward:
    return forward_service.LiveUnboundForward(
        uuid=uuid, type="dot", domain=domain, server="1.1.1.1", port="853"
    )


def _forward_yaml(name: str, domain: str) -> ResourceConfig:
    return ResourceConfig(
        name=name, type=FORWARDS, provider="opnsense@fw-b", config=_forward_config(domain)
    )


def _rule_yaml(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type=RULES,
        provider="opnsense@fw-b",
        config={"interface": "lan", "description": f"{name} desc"},
    )


def _rule_live(uuid: str, name: str) -> rule_service.LiveFirewallRule:
    return rule_service.LiveFirewallRule(
        uuid=uuid,
        managed_name=name,
        description="",
        raw={"uuid": uuid, "description": f"[infrafoundry:{name}]"},
    )


def _all_deletes(service: MagicMock) -> list[str]:
    """UUIDs deleted over every apply_diff call (the delete phase is a separate call)."""
    return [d.uuid for call in service.apply_diff.call_args_list for d in call.args[0].deletes]


def _service(live: list[Any], module: Any) -> MagicMock:
    service = MagicMock()
    service.search.return_value = live
    service.compute_diff.side_effect = module.compute_diff
    service.apply_diff.side_effect = lambda diff: {
        "created": len(diff.adds),
        "updated": len(diff.updates),
        "deleted": len(diff.deletes),
    }
    return service


@pytest.fixture
def state(tmp_path: Path) -> StateManager:
    manager = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
    manager.initialize()
    return manager


def _provider(tmp_path: Path, scope: Any) -> MagicMock:
    provider = MagicMock()
    provider.name = "opnsense@fw-b"
    provider._current_environment = "dev"
    provider.firewall_label.return_value = "fw-b"
    provider.config_dir = tmp_path
    provider.ha_sync_scope.return_value = scope
    provider.get_direct_api_resource_types.return_value = {
        FORWARDS: UnboundForwardManager,
        RULES: FirewallRuleManager,
    }
    return provider


@pytest.fixture
def provider(tmp_path: Path) -> MagicMock:
    return _provider(tmp_path, SYNCED)


def _runner() -> tuple[OPNsenseDirectRunner, StringIO]:
    out = StringIO()
    return OPNsenseDirectRunner(console=Console(file=out, width=300, force_terminal=False)), out


def _track(state: StateManager, deployment_id: int, rtype: str, name: str, cfg: Any) -> None:
    state.track_resource(
        deployment_id=deployment_id,
        environment="dev",
        provider="opnsense@fw-b",
        resource_type=rtype,
        name=name,
        state=ResourceState.ACTIVE,
        config=cfg,
    )


def _managed(state: StateManager) -> Any:
    return build_managed_resources(
        state.get_managed_resources("dev", "opnsense@fw-b"), "opnsense@fw-b"
    )


def _release(state: StateManager, deployment_id: int, result: dict[str, Any], managed: Any) -> None:
    DeploymentExecutor(
        runner_registry=MagicMock(),
        state_manager=state,
        event_manager=MagicMock(),
        providers={},
    )._record_released_resources(
        result.get("released_resources"),
        managed,
        deployment_id=deployment_id,
        env_name="dev",
        provider_name="opnsense@fw-b",
    )


def _load(rows: list[ResourceConfig]) -> Any:
    return patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=rows)


# ---------------------------------------------------------------------------
# plan, drift, destroy, ids
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("other_types", [False, True])
def test_plan_skips_synced_type_and_says_so_once(
    state: StateManager, provider: MagicMock, other_types: bool
) -> None:
    """The issue's reproduction: synced rows and YAML on the backup plan no change."""
    deployment_id = state.create_deployment("dev", "apply")
    _track(state, deployment_id, FORWARDS, "f1", _forward_config("mine.lan"))
    yaml_rows = [_forward_yaml("f1", "mine.lan")]
    rule_live = [_rule_live("u1", "r1")]
    if other_types:
        yaml_rows.append(_rule_yaml("r1"))
    runner, out = _runner()

    with _load(yaml_rows), patch(FORWARD_SERVICE) as forwards, patch(RULE_SERVICE) as rules:
        rules.from_environment.return_value = _service(rule_live, rule_service)
        plan = runner.plan(provider, managed_resources=_managed(state))

    forwards.from_environment.assert_not_called()
    assert "unbound" not in plan["changes_summary"]
    assert plan["has_changes"] is other_types  # only the rule, which is not synced
    assert out.getvalue().count(SKIP_LINE) == 1
    assert "opnsense_direct[fw-b]" in out.getvalue()


def test_plan_without_a_scope_dispatches_everything(state: StateManager, tmp_path: Path) -> None:
    provider = _provider(tmp_path, None)
    runner, out = _runner()
    with _load([_forward_yaml("f1", "mine.lan")]), patch(FORWARD_SERVICE) as forwards:
        forwards.from_environment.return_value = _service([], forward_service)
        plan = runner.plan(provider, managed_resources=_managed(state))
    forwards.from_environment.assert_called_once()
    assert plan["has_changes"] is True
    assert "skipped" not in out.getvalue()


def test_plan_is_unchanged_when_only_synced_live_objects_change(
    provider: MagicMock,
) -> None:
    key = b"k" * 32
    results = []
    for live in ([], [_forward_live("u1", "x.lan")]):
        runner, _ = _runner()
        with (
            _load([_forward_yaml("f1", "mine.lan")]),
            patch(FORWARD_SERVICE) as forwards,
            patch(RULE_SERVICE),
        ):
            forwards.from_environment.return_value = _service(live, forward_service)
            results.append(runner.plan(provider, managed_resources={}, plan_key=key))
    assert results[0]["fingerprint"] == results[1]["fingerprint"]


def test_drift_runs_and_ids_skip_synced_types(provider: MagicMock) -> None:
    runner, _ = _runner()
    with (
        _load([_forward_yaml("f1", "mine.lan")]),
        patch(FORWARD_SERVICE) as forwards,
        patch.object(UnboundForwardManager, "get_resource_ids") as ids,
    ):
        plan = runner.plan(provider, add_only=True, read_only=True, managed_resources={})
        assert runner.get_resource_ids(provider) == {}
    forwards.from_environment.assert_not_called()
    ids.assert_not_called()
    assert plan["has_changes"] is False


def test_destroy_skips_synced_types_and_destroys_the_rest(provider: MagicMock) -> None:
    runner, out = _runner()
    rows = [_forward_yaml("f1", "mine.lan"), _rule_yaml("r1")]
    with (
        _load(rows),
        patch.object(UnboundForwardManager, "destroy") as forward_destroy,
        patch.object(
            FirewallRuleManager, "destroy", return_value={"resources_destroyed": 1}
        ) as rule_destroy,
    ):
        result = runner.destroy(provider)
    forward_destroy.assert_not_called()
    rule_destroy.assert_called_once()
    assert result["success"] is True
    assert result["resources_destroyed"] == 1
    assert out.getvalue().count(SKIP_LINE) == 1


def test_a_failing_hook_fails_every_entry_before_any_manager(provider: MagicMock) -> None:
    provider.ha_sync_scope.side_effect = RuntimeError("config does not load")
    runner, _ = _runner()
    with _load([_forward_yaml("f1", "mine.lan")]), patch(FORWARD_SERVICE) as forwards:
        plan = runner.plan(provider, managed_resources={})
        applied = runner.apply(provider, managed_resources={})
        destroyed = runner.destroy(provider)
    forwards.from_environment.assert_not_called()
    assert plan["success"] is False
    assert "config does not load" in str(plan["error"])
    assert applied["success"] is False
    assert destroyed["success"] is False


# ---------------------------------------------------------------------------
# apply and state
# ---------------------------------------------------------------------------


def test_full_apply_releases_synced_rows_without_touching_the_box(
    state: StateManager, provider: MagicMock
) -> None:
    """No type is dispatched, yet the rows are marked DELETED."""
    deployment_id = state.create_deployment("dev", "apply")
    _track(state, deployment_id, FORWARDS, "f1", _forward_config("mine.lan"))
    runner, _ = _runner()
    managed = _managed(state)

    with _load([]), patch(FORWARD_SERVICE) as forwards:
        plan = runner.plan(provider, managed_resources=managed)
        assert plan["has_changes"] is False
        assert _managed(state) == managed  # a plan releases nothing
        result = runner.apply(provider, managed_resources=managed)

    forwards.from_environment.assert_not_called()
    assert result["success"] is True
    assert result["released_resources"] == [{"resource_type": FORWARDS, "name": "f1"}]
    _release(state, deployment_id, dict(result), managed)
    assert _managed(state) == {}


def test_filtered_and_add_only_applies_release_nothing(
    state: StateManager, provider: MagicMock
) -> None:
    deployment_id = state.create_deployment("dev", "apply")
    _track(state, deployment_id, FORWARDS, "f1", _forward_config("mine.lan"))
    runner, _ = _runner()
    with _load([_rule_yaml("r1")]), patch(FORWARD_SERVICE), patch(RULE_SERVICE) as rules:
        rules.from_environment.return_value = _service([], rule_service)
        by_add_only = runner.apply(provider, managed_resources=_managed(state), add_only=True)
        by_filter = runner.apply(
            provider, managed_resources=_managed(state), target_resources=["r1"]
        )
    assert "released_resources" not in by_add_only
    assert "released_resources" not in by_filter


def test_synced_item_removed_later_deletes_nothing(state: StateManager, tmp_path: Path) -> None:
    """After the release the rows are gone, so the type is not even dispatched."""
    provider = _provider(tmp_path, {"primary": "fw-a", "synced": {}, "unknown": []})
    runner, _ = _runner()
    with _load([]), patch(FORWARD_SERVICE) as forwards:
        result = runner.apply(provider, managed_resources=_managed(state))
    forwards.from_environment.assert_not_called()
    assert result["resources_deleted"] == 0


def test_unknown_scope_deletes_nothing_but_still_adds_and_updates(
    state: StateManager, tmp_path: Path
) -> None:
    provider = _provider(tmp_path, UNKNOWN)
    deployment_id = state.create_deployment("dev", "apply")
    _track(state, deployment_id, FORWARDS, "gone", _forward_config("gone.lan"))
    live = [_forward_live("u-gone", "gone.lan")]
    runner, out = _runner()
    service = _service(live, forward_service)

    with _load([_forward_yaml("new", "new.lan")]), patch(FORWARD_SERVICE) as forwards:
        forwards.from_environment.return_value = service
        result = runner.apply(provider, managed_resources=_managed(state))

    diff = service.apply_diff.call_args.args[0]
    assert diff.deletes == []
    assert [a.domain for a in diff.adds] == ["new.lan"]
    assert "released_resources" not in result
    assert "Declare sync_items on fw-a" in out.getvalue()
    assert set(_managed(state)) == {FORWARDS}  # the row stays


# ---------------------------------------------------------------------------
# marker types on a backup
# ---------------------------------------------------------------------------


def _rules_only(tmp_path: Path) -> MagicMock:
    provider = _provider(tmp_path, {"primary": "fw-a", "synced": {}, "unknown": []})
    provider.get_direct_api_resource_types.return_value = {RULES: FirewallRuleManager}
    return provider


def test_backup_declaring_one_rule_keeps_the_synced_copies(
    state: StateManager, tmp_path: Path
) -> None:
    provider = _rules_only(tmp_path)
    live = [_rule_live("u1", "copy-1"), _rule_live("u2", "copy-2")]
    runner, _ = _runner()

    for _ in range(2):  # the second apply behaves the same
        service = _service(list(live), rule_service)
        with _load([_rule_yaml("mine")]), patch(RULE_SERVICE) as rules:
            rules.from_environment.return_value = service
            plan = runner.plan(provider, managed_resources=_managed(state))
            result = runner.apply(provider, managed_resources=_managed(state))
        assert "1 to add" in plan["changes_summary"]
        assert "2 unmanaged (kept)" in plan["changes_summary"]
        diff = service.apply_diff.call_args.args[0]
        assert [a.name for a in diff.adds] == ["mine"]
        assert _all_deletes(service) == []
        assert result["resources_deleted"] == 0


def test_rule_the_backup_applied_itself_is_still_deleted(
    state: StateManager, tmp_path: Path
) -> None:
    provider = _rules_only(tmp_path)
    deployment_id = state.create_deployment("dev", "apply")
    _track(state, deployment_id, RULES, "mine-old", {"interface": "lan"})
    live = [_rule_live("u1", "mine-old"), _rule_live("u2", "copy-1")]
    service = _service(live, rule_service)
    runner, _ = _runner()

    with _load([_rule_yaml("mine")]), patch(RULE_SERVICE) as rules:
        rules.from_environment.return_value = service
        runner.apply(provider, managed_resources=_managed(state))

    assert _all_deletes(service) == ["u1"]


def test_primary_and_flat_configuration_keep_marker_deletes(
    state: StateManager, tmp_path: Path
) -> None:
    """No scope: the marker manager gets no new keyword and deletes every marked rule."""
    provider = _provider(tmp_path, None)
    provider.get_direct_api_resource_types.return_value = {RULES: FirewallRuleManager}
    live = [_rule_live("u2", "copy-1")]
    service = _service(live, rule_service)
    runner, _ = _runner()

    with (
        _load([_rule_yaml("mine")]),
        patch(RULE_SERVICE) as rules,
        patch.object(FirewallRuleManager, "apply", return_value={}) as apply,
    ):
        rules.from_environment.return_value = service
        runner.apply(provider, managed_resources=_managed(state))
    assert "managed_resources" not in apply.call_args.kwargs

    with _load([_rule_yaml("mine")]), patch(RULE_SERVICE) as rules:
        rules.from_environment.return_value = service
        runner.apply(provider, managed_resources=_managed(state))
    assert _all_deletes(service) == ["u2"]


# ---------------------------------------------------------------------------
# managers
# ---------------------------------------------------------------------------


def test_keep_unmanaged_marked_leaves_none_and_declared_names_alone() -> None:
    diff = rule_service.Diff(deletes=[_rule_live("u1", "a"), _rule_live("u2", "b")])
    keep_unmanaged_marked(diff, set(), None)
    assert len(diff.deletes) == 2
    managed = [ResourceConfig(name="a", type=RULES, provider="opnsense", config={})]
    keep_unmanaged_marked(diff, {"b"}, managed)
    assert len(diff.deletes) == 2
    keep_unmanaged_marked(diff, set(), managed)
    assert [d.uuid for d in diff.deletes] == ["u1"]
    assert [d.uuid for d in diff.unmanaged] == ["u2"]
    assert diff.is_empty is False


def _nat_live(uuid: str, name: str) -> nat_service.LiveNATRule:
    return nat_service.LiveNATRule(
        uuid=uuid,
        kind="outbound",
        managed_name=name,
        description="",
        raw={"uuid": uuid, "description": f"[infrafoundry:{name}]"},
    )


def _nat_yaml(name: str) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="firewall.nat",
        provider="opnsense",
        config={"kind": "outbound", "interface": "wan", "target": "wanip", "description": "d"},
    )


def test_nat_backup_keeps_synced_rules_but_deletes_extra_copies_of_a_declared_name(
    tmp_path: Path,
) -> None:
    live = [_nat_live("u1", "copy-1"), _nat_live("u2", "mine"), _nat_live("u3", "mine")]
    service = MagicMock()
    service.search_all.return_value = live
    service.compute_diff.side_effect = nat_service.compute_diff
    with patch(NAT_SERVICE) as svc_cls:
        svc_cls.from_environment.return_value = service
        diff = NATRuleManager(tmp_path).plan("dev", [_nat_yaml("mine")], managed_resources=[])
    assert [d.uuid for d in diff.unmanaged] == ["u1"]
    assert len(diff.deletes) == 1
    assert diff.deletes[0].managed_name == "mine"


def test_cron_backup_keeps_synced_jobs(tmp_path: Path) -> None:
    live = [
        cron_service.LiveCronJob(
            uuid="u1", managed_name="copy-1", description="", origin="", raw={"uuid": "u1"}
        ),
    ]
    service = MagicMock()
    service.search.return_value = live
    service.compute_diff.side_effect = cron_service.compute_diff
    job = ResourceConfig(
        name="mine",
        type="cron.jobs",
        provider="opnsense",
        config={"command": "date", "minutes": "0"},
    )
    with patch(CRON_SERVICE) as svc_cls, patch.object(cron_service, "plugin_conflicts"):
        svc_cls.from_environment.return_value = service
        diff = CronJobsManager(tmp_path).plan("dev", [job], managed_resources=[])
    assert [d.uuid for d in diff.unmanaged] == ["u1"]
    assert diff.deletes == []
