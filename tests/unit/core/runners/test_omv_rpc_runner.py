"""OmvRpcRunner: plan output, drift counts, apply, destroy and managed dispatch (#2190)."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from rich.console import Console

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_registry_service import ProviderRegistryService
from infrafoundry.core.runners.omv_rpc_runner import OmvRpcRunner
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.mikrotik import MikroTikProvider
from infrafoundry.providers.omv import OmvProvider
from infrafoundry.providers.omv.components.nfs_share import NfsApplyResult, NfsPlan, Step

pytestmark = pytest.mark.unit

KEY = ("data", "192.0.2.0/24")
REPLACE = [
    Step("create", "a", ("data", "198.51.100.0/24"), "", {}, "new", True),
    Step("delete", "a", KEY, "u", {"uuid": "u"}, "old", True),
]


def _provider(tmp_path: Path) -> OmvProvider:
    provider = OmvProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def _runner() -> tuple[OmvRpcRunner, io.StringIO]:
    out = io.StringIO()
    return OmvRpcRunner(Console(file=out, width=200, no_color=True)), out


def test_other_providers_are_ignored(tmp_path: Path) -> None:
    runner, _ = _runner()
    other = MikroTikProvider(tmp_path, tmp_path / "generated")
    assert not runner.plan(other)["has_changes"]
    assert runner.apply(other)["success"]
    assert runner.destroy(other)["success"]
    assert runner.get_resource_ids(other) == {}
    assert not runner.needs_managed_dispatch(other, {"nfs_share": [_row()]})


def test_plan_prints_and_counts_a_replacement_as_create_and_delete(tmp_path: Path) -> None:
    runner, out = _runner()
    plan = NfsPlan(
        steps=REPLACE,
        warnings=["a warning"],
        unmanaged={"nfs_share": ["data [*]"]},
    )
    with (
        patch.object(OmvRpcRunner, "_load_resources", return_value=[]),
        patch.object(OmvProvider, "rpc_plan", return_value=plan),
    ):
        result = runner.plan(_provider(tmp_path), add_only=True)
    drift = runner.parse_plan_for_drift(result)
    assert (drift["to_add"], drift["to_destroy"]) == (1, 1)
    output = out.getvalue()
    assert "omv_rpc: delete nfs_share 'a' old" in output
    assert "a warning" in output and "unmanaged (kept): data [*]" in output


def test_apply_passes_the_modes_separately(tmp_path: Path) -> None:
    runner, _ = _runner()
    outcome = NfsApplyResult(
        outcomes=[ResourceOutcome("omv_nfs_share.a", "update", "a")],
        counts={"create": 1, "update": 0, "delete": 1},
        released=[{"resource_type": "nfs_share", "name": "b"}],
    )
    with (
        patch.object(OmvRpcRunner, "_load_resources", return_value=[]),
        patch.object(OmvProvider, "rpc_apply", return_value=outcome) as apply,
    ):
        result = runner.apply(_provider(tmp_path), target_resources=["a"])
    assert apply.call_args.kwargs["add_only"] is False
    assert apply.call_args.kwargs["target_resources"] == ["a"]
    assert result["success"]
    assert (result["resources_created"], result["resources_deleted"]) == (1, 1)
    assert result["released_resources"] == outcome.released


def test_apply_and_destroy_failures(tmp_path: Path) -> None:
    runner, out = _runner()
    failed = NfsApplyResult(error="refused", warnings=["careful"])
    with (
        patch.object(OmvRpcRunner, "_load_resources", return_value=[]),
        patch.object(OmvProvider, "rpc_apply", return_value=failed),
        patch.object(OmvProvider, "rpc_destroy", return_value=failed),
    ):
        assert runner.apply(_provider(tmp_path))["error"] == "refused"
        assert runner.destroy(_provider(tmp_path))["error"] == "refused"
    assert out.getvalue().count("careful") == 2


def _row() -> ResourceConfig:
    return ResourceConfig(name="a", type="nfs_share", provider="omv", config={})


def test_needs_managed_dispatch_only_with_share_rows(tmp_path: Path) -> None:
    runner, _ = _runner()
    assert runner.needs_managed_dispatch(_provider(tmp_path), {"nfs_share": [_row()]})
    assert not runner.needs_managed_dispatch(_provider(tmp_path), {"nfs_share": []})
    assert not runner.needs_managed_dispatch(_provider(tmp_path), {"other": [_row()]})


def test_runner_is_registered_by_default(tmp_path: Path) -> None:
    service = ProviderRegistryService(base_output_dir=tmp_path, config_manager=Mock())
    assert "omv_rpc" in service.runner_registry.list_runners()
