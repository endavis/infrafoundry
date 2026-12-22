"""``infra destroy`` records and cleans up each resource by its own outcome (#2034)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.events import EventAbortedError, EventManager, EventType
from infrafoundry.core.exceptions import TerraformError
from infrafoundry.core.orchestrator_workflows import DestroyOrchestrator, ProviderResourceBatch
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.runners.base_runner import BaseRunner
from infrafoundry.core.state import ResourceState
from infrafoundry.core.types import ResourceOutcome

pytestmark = pytest.mark.unit

_JUMP = {"jumphost": "ansible@jump.example"}


def _vm(name: str, provider: str, events: dict[str, Any] | None = None) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="vm",
        provider=provider,
        config={"id": name},
        package_variables=_JUMP,
        events=events,
    )


def _deleted(name: str, address: str | None = None) -> ResourceOutcome:
    return ResourceOutcome(
        address=address or f"proxmox_vm.{name}", action="delete", resource_name=name
    )


def _failure(outcomes: list[ResourceOutcome] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"success": False, "exit_code": 1, "error": "prevent_destroy"}
    if outcomes is not None:
        result["resource_outcomes"] = outcomes
    return result


def _success(outcomes: list[ResourceOutcome] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"success": True, "exit_code": 0}
    if outcomes is not None:
        result["resource_outcomes"] = outcomes
    return result


class _Rig:
    """A destroy of several providers served by one scripted runner."""

    def __init__(
        self,
        providers: dict[str, list[ResourceConfig]],
        results: list[Any],
        *,
        remaining: Any = None,
        event_manager: Any = None,
        env_events: dict[str, Any] | None = None,
        state: Any = None,
    ) -> None:
        self.state = state if state is not None else MagicMock()
        if state is None:
            self.state.create_deployment.return_value = 50
        self.ids: dict[str, int] = {}
        if state is None:
            self.state.track_resource.side_effect = self._track
        self.events = event_manager if event_manager is not None else MagicMock()
        if isinstance(self.events, MagicMock):
            self.events.emit_event.return_value = []
        self.runner = MagicMock()
        self.runner.priority = 0
        self.runner.is_iac_runner = True
        self.runner.destroy = MagicMock(side_effect=results)
        self.runner.verify_destroyed = MagicMock(
            side_effect=remaining if callable(remaining) else None,
            return_value=remaining if remaining is not None and not callable(remaining) else [],
        )
        registry = MagicMock()
        registry.list_runners.return_value = ["terraform"]
        self.resources = [r for rs in providers.values() for r in rs]
        self.orchestrator = DestroyOrchestrator(
            Console(record=True, width=200),
            self.state,
            self.events,
            registry,
            get_providers=lambda: cast(
                "dict[str, ProviderBase]", {p: MagicMock() for p in providers}
            ),
            load_resources=lambda env: (self.resources, providers),
            iter_provider_batches=lambda rbp, filt, rev, env: [
                ProviderResourceBatch(name, rbp[name], 1) for name in providers
            ],
            get_current_user=lambda: "tester",
            load_environment=lambda env: EnvironmentConfig(
                name="dev", secrets={}, events=env_events or {}
            ),
        )
        self.orchestrator.runners = cast("dict[str, BaseRunner]", {"terraform": self.runner})
        self.resource_hooks = MagicMock()
        self.env_hooks = MagicMock()
        self.orchestrator._execute_resource_hooks = self.resource_hooks  # type: ignore[method-assign]
        self.orchestrator._execute_env_hooks = self.env_hooks  # type: ignore[method-assign]

    def _track(self, **kwargs: Any) -> MagicMock:
        row_id = self.ids.setdefault(kwargs["name"], len(self.ids) + 1)
        return MagicMock(id=row_id, terraform_id=None)

    def destroy(self, **options: Any) -> dict[str, Any]:
        return self.orchestrator.destroy(
            env_name="dev",
            resource_filter=None,
            auto_approve=True,
            confirm_callback=lambda: True,
            **options,
        )

    def states(self) -> dict[str, ResourceState]:
        by_id = {v: k for k, v in self.ids.items()}
        final: dict[str, ResourceState] = {}
        for call in self.state.update_resource_state.call_args_list:
            final[by_id[call.kwargs["resource_id"]]] = call.kwargs["state"]
        return final

    def emitted(self, event_type: EventType) -> list[Any]:
        return [c for c in self.events.emit_event.call_args_list if c.args[0] == event_type]


def _clean(forget: Any = None, tailnet: Any = None) -> Any:
    from contextlib import ExitStack

    stack = ExitStack()
    forget_mock = stack.enter_context(
        patch(
            "infrafoundry.core.orchestrator_workflows.forget_on_jumphost",
            return_value=None,
            **({"side_effect": forget} if forget else {}),
        )
    )
    tailnet_mock = stack.enter_context(
        patch(
            "infrafoundry.core.orchestrator_workflows._remove_tailnet_devices",
            **({"side_effect": tailnet} if tailnet else {}),
        )
    )
    return stack, forget_mock, tailnet_mock


def _two_providers() -> dict[str, list[ResourceConfig]]:
    return {
        "prov_a": [_vm("a1", "prov_a")],
        "prov_b": [_vm("b1", "prov_b"), _vm("b2", "prov_b")],
    }


class TestPartialFailure:
    def test_deleted_resources_are_recorded_and_cleaned_the_rest_failed(self) -> None:
        rig = _Rig(
            _two_providers(),
            [_success([_deleted("a1")]), _failure([_deleted("b1")])],
            remaining=lambda _p, names: [n for n in names if n == "b2"],
        )
        stack, forget, tailnet = _clean()
        with stack, pytest.raises(TerraformError, match="prevent_destroy"):
            rig.destroy()

        assert rig.states() == {
            "a1": ResourceState.DELETED,
            "b1": ResourceState.DELETED,
            "b2": ResourceState.ERROR,
        }
        forget.assert_called_once_with("ansible@jump.example", ["a1", "b1"])
        assert [r.name for r in tailnet.call_args.args[1]] == ["a1", "b1"]

    def test_group_handlers_and_resource_hooks_follow_the_deleted_resources(self) -> None:
        rig = _Rig(
            _two_providers(),
            [_success([_deleted("a1")]), _failure([_deleted("b1")])],
            remaining=lambda _p, names: [n for n in names if n == "b2"],
        )
        stack, _, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy()

        aggregate = [
            c
            for c in rig.emitted(EventType.RESOURCE_DELETED)
            if not c.kwargs.get("resource_scoped")
        ]
        assert [c.args[2]["resources"] for c in aggregate] == [["a1", "b1"]]
        hooked = [
            c.args[2].name
            for c in rig.resource_hooks.call_args_list
            if c.args[1] == "after_destroy"
        ]
        assert hooked == ["a1", "b1"]
        # The environment's after_destroy only follows a destroy that succeeded as a whole.
        assert [c.args[1] for c in rig.env_hooks.call_args_list] == ["before_destroy"]
        assert rig.emitted(EventType.AFTER_DESTROY) == []
        assert rig.emitted(EventType.DESTROY_FAILED) != []

    def test_an_object_left_behind_keeps_the_resource_failed(self) -> None:
        # The VM's primary object is gone but a helper object remains in state.
        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b")]},
            [_failure([_deleted("b1")])],
            remaining=lambda _p, _n: ["b1"],
        )
        stack, forget, tailnet = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy()

        assert rig.states() == {"b1": ResourceState.ERROR}
        forget.assert_not_called()
        assert tailnet.call_args.args[1] == []

    def test_helper_object_outcomes_do_not_count_as_a_deleted_resource(self) -> None:
        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b")]},
            [_failure([_deleted("b1", "proxmox_file.cloudinit_b1")])],
        )
        provider = rig.orchestrator._get_providers()["prov_b"]
        provider.get_helper_terraform_name_prefixes.return_value = ("cloudinit",)  # type: ignore[attr-defined]
        rig.orchestrator._get_providers = lambda: {"prov_b": provider}
        stack, _, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy()

        assert rig.states() == {"b1": ResourceState.ERROR}

    def test_a_runner_that_raises_reports_nothing_deleted(self) -> None:
        rig = _Rig(
            _two_providers(),
            [_success([_deleted("a1")]), RuntimeError("terraform crashed")],
        )
        stack, forget, _ = _clean()
        with stack, pytest.raises(RuntimeError, match="terraform crashed"):
            rig.destroy()

        assert rig.states() == {
            "a1": ResourceState.DELETED,
            "b1": ResourceState.ERROR,
            "b2": ResourceState.ERROR,
        }
        forget.assert_called_once_with("ansible@jump.example", ["a1"])

    def test_an_unanswering_verifier_counts_every_outcome_as_present(self) -> None:
        def broken(_p: Any, _n: Any) -> list[str]:
            raise OSError("state unreadable")

        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b")]}, [_failure([_deleted("b1")])], remaining=broken
        )
        stack, forget, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy()

        assert rig.states() == {"b1": ResourceState.ERROR}
        forget.assert_not_called()

    def test_a_later_provider_is_not_destroyed_after_a_failure(self) -> None:
        providers = {
            "prov_a": [_vm("a1", "prov_a")],
            "prov_b": [_vm("b1", "prov_b")],
            "prov_c": [_vm("c1", "prov_c")],
        }
        rig = _Rig(providers, [_success([_deleted("a1")]), _failure([])])
        stack, _, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy()

        assert rig.runner.destroy.call_count == 2

    @pytest.mark.parametrize("step", ["generate", "before_destroy"])
    def test_earlier_providers_are_cleaned_when_a_later_one_cannot_start(self, step: str) -> None:
        providers = _two_providers()  # destroyed in this order
        first, second = providers
        rig = _Rig(providers, [_success([_deleted(r.name) for r in providers[first]])])

        def hook(_env: Any, name: str, _resource: Any, provider: str) -> None:
            if step == "before_destroy" and name == step and provider == second:
                raise RuntimeError("cannot start")

        def generate(_provider: Any, name: str, *_args: Any) -> None:
            if step == "generate" and name == second:
                raise RuntimeError("cannot start")

        rig.resource_hooks.side_effect = hook
        stack, forget, _tailnet = _clean()
        with (
            stack,
            patch(
                "infrafoundry.core.orchestrator_workflows._regenerate_iac_configs",
                side_effect=generate,
            ),
            pytest.raises(RuntimeError, match="cannot start"),
        ):
            rig.destroy()

        assert rig.runner.destroy.call_count == 1
        assert forget.called
        assert {rig.states()[r.name] for r in providers[first]} == {ResourceState.DELETED}


class TestCleanupErrors:
    def test_a_failed_cleanup_stops_before_the_next_provider(self) -> None:
        providers = _two_providers()
        first = next(iter(providers))
        rig = _Rig(providers, [_success([_deleted(r.name) for r in providers[first]])])

        def hook(_env: Any, name: str, *_args: Any) -> None:
            if name == "after_destroy":
                raise RuntimeError("cleanup aborted")

        rig.resource_hooks.side_effect = hook
        stack, _forget, _tailnet = _clean()
        with stack, pytest.raises(RuntimeError, match="cleanup aborted"):
            rig.destroy()

        assert rig.runner.destroy.call_count == 1

    def test_a_cleanup_error_is_added_and_the_other_cleanups_still_run(self) -> None:
        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b")]},
            [_failure([_deleted("b1")])],
            remaining=[],
        )
        stack, forget, _ = _clean(tailnet=RuntimeError("tailnet down"))
        with stack, pytest.raises(TerraformError, match="prevent_destroy") as raised:
            rig.destroy()

        forget.assert_called_once()
        assert any("tailnet down" in note for note in raised.value.__notes__)
        assert "prevent_destroy" in str(raised.value)

    def test_an_on_destroy_abort_does_not_stop_the_other_resources(self) -> None:
        events = {"on_destroy": [{"type": "script", "script": "x.sh"}]}
        providers = {"prov_b": [_vm("b1", "prov_b", events), _vm("b2", "prov_b", events)]}
        manager = MagicMock()
        result = MagicMock(success=False, abort=True, reason="boom", handler_name="h")
        manager.emit_event.side_effect = lambda *a, **k: (
            [result] if k.get("resource") == "b1" else []
        )
        rig = _Rig(
            providers,
            [_success([_deleted("b1"), _deleted("b2")])],
            event_manager=manager,
        )
        stack, _, _ = _clean()
        with stack, pytest.raises(EventAbortedError):
            rig.destroy()

        scoped = [
            c.kwargs["resource"]
            for c in rig.emitted(EventType.RESOURCE_DELETED)
            if "resource" in c.kwargs
        ]
        assert scoped == ["b1", "b2"]
        assert rig.states() == {"b1": ResourceState.DELETED, "b2": ResourceState.DELETED}


class TestSuccess:
    def test_on_destroy_handlers_run_once_however_many_objects_were_deleted(self) -> None:
        events = {"on_destroy": [{"type": "script", "script": "x.sh"}]}
        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b", events)]},
            [_success([_deleted("b1"), _deleted("b1", "proxmox_vm_extra.b1")])],
        )
        stack, _, _ = _clean()
        with stack:
            rig.destroy()

        scoped = [c for c in rig.emitted(EventType.RESOURCE_DELETED) if "resource" in c.kwargs]
        assert len(scoped) == 1

    def test_a_resource_without_a_delete_outcome_is_recorded_gone_without_cleanup(self) -> None:
        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b"), _vm("b2", "prov_b")]},
            [_success([_deleted("b1")])],
        )
        stack, forget, _ = _clean()
        with stack:
            rig.destroy()

        assert rig.states() == {"b1": ResourceState.DELETED, "b2": ResourceState.DELETED}
        forget.assert_called_once_with("ansible@jump.example", ["b1"])
        assert (
            "recorded as gone without a delete outcome: b2"
            in rig.orchestrator.console.export_text()
        )

    def test_a_runner_without_outcomes_deletes_and_cleans_every_resource(self) -> None:
        events = {"on_destroy": [{"type": "script", "script": "x.sh"}]}
        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b", events), _vm("b2", "prov_b")]},
            [_success()],
        )
        stack, forget, _ = _clean()
        with stack:
            rig.destroy()

        assert rig.states() == {"b1": ResourceState.DELETED, "b2": ResourceState.DELETED}
        forget.assert_called_once_with("ansible@jump.example", ["b1", "b2"])
        scoped = [
            c.kwargs["resource"]
            for c in rig.emitted(EventType.RESOURCE_DELETED)
            if "resource" in c.kwargs
        ]
        assert scoped == ["b1"]

    def test_a_runner_without_outcomes_that_fails_fails_every_resource(self) -> None:
        rig = _Rig({"prov_b": [_vm("b1", "prov_b"), _vm("b2", "prov_b")]}, [_failure()])
        stack, forget, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy()

        assert rig.states() == {"b1": ResourceState.ERROR, "b2": ResourceState.ERROR}
        forget.assert_not_called()

    def test_success_with_a_resource_still_in_state_fails_only_that_resource(self) -> None:
        rig = _Rig(
            {"prov_b": [_vm("b1", "prov_b"), _vm("b2", "prov_b")]},
            [_success([_deleted("b1"), _deleted("b2")])],
            remaining=lambda _p, names: [n for n in names if n == "b2"],
        )
        stack, forget, _ = _clean()
        with stack, pytest.raises(TerraformError, match="b2"):
            rig.destroy()

        assert rig.states() == {"b1": ResourceState.DELETED, "b2": ResourceState.ERROR}
        forget.assert_called_once_with("ansible@jump.example", ["b1"])


class TestHandlerCheck:
    def _real_rig(
        self, events: dict[str, Any] | None, env_events: dict[str, Any] | None = None
    ) -> _Rig:
        resource = _vm("b1", "prov_b", events)
        return _Rig(
            {"prov_b": [resource]},
            [_success([_deleted("b1")])],
            event_manager=EventManager(),
            env_events=env_events,
        )

    def test_an_unbuildable_destroy_handler_fails_before_anything_is_destroyed(self) -> None:
        rig = self._real_rig({"on_destroy": [{"type": "script"}]})
        stack, _, _ = _clean()
        with stack, pytest.raises(EventAbortedError, match="Cannot build handler"):
            rig.destroy()

        rig.runner.destroy.assert_not_called()
        rig.state.track_resource.assert_not_called()

    def test_continue_on_error_lets_the_destroy_go_on(self) -> None:
        rig = self._real_rig({"on_destroy": [{"type": "script", "continue_on_error": True}]})
        stack, _, _ = _clean()
        with stack:
            rig.destroy()

        rig.runner.destroy.assert_called_once()

    def test_a_handler_that_a_destroy_never_fires_does_not_block_it(self) -> None:
        rig = self._real_rig({"on_create": [{"type": "script"}]})
        stack, _, _ = _clean()
        with stack:
            rig.destroy()

        rig.runner.destroy.assert_called_once()

    def test_a_configured_handler_of_another_event_does_not_block_it(self) -> None:
        rig = self._real_rig(None, {"on_create": [{"type": "bogus"}]})
        stack, _, _ = _clean()
        with stack:
            rig.destroy()

        rig.runner.destroy.assert_called_once()

    def test_a_configured_destroy_handler_that_cannot_be_built_blocks_it(self) -> None:
        rig = self._real_rig(None, {"on_destroy": [{"type": "bogus"}]})
        stack, _, _ = _clean()
        with stack, pytest.raises(EventAbortedError):
            rig.destroy()

        rig.runner.destroy.assert_not_called()

    def test_only_the_resources_in_scope_are_checked(self) -> None:
        bad = _vm("other", "prov_b", {"on_destroy": [{"type": "script"}]})
        good = _vm("b1", "prov_b")
        rig = _Rig(
            {"prov_b": [good, bad]},
            [_success([_deleted("b1")])],
            event_manager=EventManager(),
        )
        stack, _, _ = _clean()
        with stack:
            rig.orchestrator.destroy(
                env_name="dev",
                resource_filter=["b1"],
                auto_approve=True,
                confirm_callback=lambda: True,
            )

        rig.runner.destroy.assert_called_once()


class TestReloadLedger:
    def test_owed_work_is_handed_to_the_runner_and_the_report_is_recorded(self) -> None:
        rig = _Rig({"prov_b": [_vm("b1", "prov_b")]}, [_success([_deleted("b1")])])
        rig.state.get_pending_reloads.return_value = ["post_apply_sync"]
        rig.runner.destroy.side_effect = None
        rig.runner.destroy.return_value = {**_success([_deleted("b1")]), "pending_reloads": []}
        stack, _, _ = _clean()
        with stack:
            rig.destroy()

        assert rig.runner.destroy.call_args.kwargs["pending_reloads"] == ["post_apply_sync"]
        rig.state.record_reload_done.assert_called_once_with(50, "prov_b", "post_apply_sync")

    def test_a_new_owed_report_is_recorded_even_when_the_destroy_failed(self) -> None:
        result = {**_failure(), "pending_reloads": ["post_apply_sync"]}
        rig = _Rig({"prov_b": [_vm("b1", "prov_b")]}, [result])
        stack, _, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy()

        rig.state.record_reload_pending.assert_called_once_with(50, "prov_b", "post_apply_sync")

    def test_no_pending_kwarg_when_nothing_is_owed(self) -> None:
        rig = _Rig({"prov_b": [_vm("b1", "prov_b")]}, [_success([_deleted("b1")])])
        rig.state.get_pending_reloads.return_value = []
        stack, _, _ = _clean()
        with stack:
            rig.destroy()

        assert "pending_reloads" not in rig.runner.destroy.call_args.kwargs


def _left(name: str) -> dict[str, Any]:
    """A successful result that left ``name`` in place on purpose (#2097)."""
    result = _success([])
    result["leftover_resources"] = [{"name": name, "message": f"{name} stays in AIQUM"}]
    return result


class TestLeftover:
    def test_a_leftover_is_recorded_failed_without_cleanup_and_the_destroy_goes_on(self) -> None:
        rig = _Rig(_two_providers(), [_left("a1"), _success([_deleted("b1"), _deleted("b2")])])
        stack, forget, _ = _clean()
        with stack:
            results = rig.destroy(allow_aiqum_leftover=True)

        assert rig.states() == {
            "a1": ResourceState.ERROR,
            "b1": ResourceState.DELETED,
            "b2": ResourceState.DELETED,
        }
        forget.assert_called_once_with("ansible@jump.example", ["b1", "b2"])
        deleted = [
            n
            for c in rig.emitted(EventType.RESOURCE_DELETED)
            for n in c.args[2].get("resources", [c.args[2].get("name")])
        ]
        assert "a1" not in deleted
        hooked = [
            c.args[2].name
            for c in rig.resource_hooks.call_args_list
            if c.args[1] == "after_destroy"
        ]
        assert hooked == ["b1", "b2"]
        assert rig.state.update_deployment_status.call_args.args[1].name == "COMPLETED"
        assert results["prov_a"]["terraform"]["leftover_resources"][0]["name"] == "a1"
        assert rig.emitted(EventType.AFTER_DESTROY) != []
        assert "a1 stays in AIQUM" in rig.orchestrator.console.export_text()

    def test_the_warning_is_printed_again_when_a_later_provider_fails(self) -> None:
        rig = _Rig(_two_providers(), [_left("a1"), _failure([_deleted("b1")])])
        stack, _, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy(allow_aiqum_leftover=True)

        text = rig.orchestrator.console.export_text()
        assert text.rindex("a1 stays in AIQUM") > text.index("prevent_destroy")
        assert rig.states()["a1"] == ResourceState.ERROR

    def test_a_leftover_and_a_later_runner_failure_still_ask_the_verifiers(self) -> None:
        rig = _Rig(
            _two_providers(),
            [_left("a1"), _failure([_deleted("b1")])],
            remaining=lambda _p, names: [n for n in names if n == "b2"],
        )
        stack, _, _ = _clean()
        with stack, pytest.raises(TerraformError):
            rig.destroy(allow_aiqum_leftover=True)

        assert rig.runner.verify_destroyed.call_count >= 1
        assert rig.states() == {
            "a1": ResourceState.ERROR,
            "b1": ResourceState.DELETED,
            "b2": ResourceState.ERROR,
        }

    def test_the_keyword_reaches_the_runner_only_when_set(self) -> None:
        rig = _Rig({"prov_a": [_vm("a1", "prov_a")]}, [_success([_deleted("a1")])])
        stack, _, _ = _clean()
        with stack:
            rig.destroy()
        assert "allow_aiqum_leftover" not in rig.runner.destroy.call_args.kwargs

        rig = _Rig({"prov_a": [_vm("a1", "prov_a")]}, [_success([_deleted("a1")])])
        stack, _, _ = _clean()
        with stack:
            rig.destroy(allow_aiqum_leftover=True)
        assert rig.runner.destroy.call_args.kwargs["allow_aiqum_leftover"] is True

    def test_a_leftover_row_stays_in_the_managed_set(self, tmp_path: Path) -> None:
        from infrafoundry.core.state import StateManager

        state = StateManager(connection_string=f"sqlite:///{tmp_path / 'state.db'}")
        state.initialize()
        seed = state.create_deployment(environment="dev", command="apply")
        state.track_resource(
            seed, "dev", "prov_a", "vm", "a1", ResourceState.ACTIVE, config={"id": "a1"}
        )
        assert [r.name for r in state.get_managed_resources("dev", "prov_a")] == ["a1"]

        rig = _Rig({"prov_a": [_vm("a1", "prov_a")]}, [_left("a1")], state=state)
        stack, _, _ = _clean()
        with stack:
            rig.destroy(allow_aiqum_leftover=True)

        managed = state.get_managed_resources("dev", "prov_a")
        assert [(r.name, r.state) for r in managed] == [("a1", ResourceState.ACTIVE)]
