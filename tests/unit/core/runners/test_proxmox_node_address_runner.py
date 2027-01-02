"""The ``proxmox_node_address`` runner and the provider hooks behind it (#2188)."""

from __future__ import annotations

from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from rich.console import Console

from infrafoundry.core.exceptions import ConfigurationError, SchemaValidationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.proxmox_node_address_runner import ProxmoxNodeAddressRunner
from infrafoundry.providers.proxmox import ProxmoxProvider
from tests.helpers.fake_proxmox_node_address import FakeCluster, declared, resource

pytestmark = pytest.mark.unit

GOOD = declared(1)[0]


@pytest.fixture
def fake() -> FakeCluster:
    return FakeCluster()


@pytest.fixture
def resources() -> list[ResourceConfig]:
    return [GOOD]


@pytest.fixture
def provider(
    tmp_path: Path, fake: FakeCluster, resources: list[ResourceConfig]
) -> Iterator[ProxmoxProvider]:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(ProxmoxNodeAddressRunner, "_load_resources", return_value=resources),
        patch.object(ProxmoxProvider, "_api_client", return_value=fake),
        patch.object(ProxmoxProvider, "_load_environment_config", return_value=Mock()),
        patch.object(ProxmoxProvider, "_node_ssh", return_value=fake),
    ):
        yield provider


def _runner(output: StringIO | None = None) -> ProxmoxNodeAddressRunner:
    return ProxmoxNodeAddressRunner(Console(file=output or StringIO(), width=200))


def test_other_providers_are_ignored() -> None:
    other: Any = type("Other", (), {"name": "omv"})()

    assert _runner().plan(other)["has_changes"] is False
    assert _runner().apply(other)["success"] is True
    assert _runner().destroy(other)["success"] is True


@pytest.mark.parametrize("resources", [[]])
def test_no_api_call_without_resources(provider: ProxmoxProvider, fake: FakeCluster) -> None:
    assert _runner().plan(provider)["success"] is True
    assert _runner().apply(provider)["success"] is True
    assert _runner().destroy(provider)["success"] is True
    assert fake.calls == []


def test_plan_drift_and_apply_count_the_nodes(provider: ProxmoxProvider) -> None:
    plan = _runner().plan(provider)
    drift = _runner().parse_plan_for_drift(plan)
    apply = _runner().apply(provider)

    assert plan["has_changes"] is True
    assert (drift["to_add"], drift["to_change"], drift["to_destroy"]) == (0, 1, 0)
    assert apply["success"] is True, apply.get("error")
    assert apply["resources_updated"] == 1


def test_a_refusal_fails_the_plan_and_the_apply(
    provider: ProxmoxProvider, fake: FakeCluster
) -> None:
    fake.nodes["pve1"]["addresses"] = []

    plan = _runner().plan(provider)
    apply = _runner().apply(provider)

    assert plan["success"] is False
    assert "node address plan refused" in plan["error"]
    assert apply["success"] is False
    assert "not on one of its interfaces" in apply["error"]
    assert fake.writes == []


@pytest.mark.parametrize("resources", [[]])
def test_a_managed_row_is_released(provider: ProxmoxProvider, fake: FakeCluster) -> None:
    result = _runner().apply(provider, managed_resources={"node_address": [GOOD]})

    assert result["success"] is True, result.get("error")
    assert result["released_resources"] == [{"resource_type": "node_address", "name": "pve1"}]
    assert fake.calls == []


def test_destroy_changes_nothing_and_says_so(provider: ProxmoxProvider, fake: FakeCluster) -> None:
    output = StringIO()

    result = _runner(output).destroy(provider)

    assert result["success"] is True
    assert result["resources_destroyed"] == 0
    assert "never changed by destroy" in output.getvalue()
    assert fake.calls == []


def test_missing_credentials_fail(tmp_path: Path) -> None:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")

    with (
        patch.object(ProxmoxProvider, "_api_client", return_value=None),
        pytest.raises(ConfigurationError),
    ):
        provider.node_address_plan("test", [GOOD])


def test_generate_terraform_checks_node_address(tmp_path: Path) -> None:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    bad = resource("bad", node="pve1", fqdn="pve1", address="192.0.2.11")

    with pytest.raises(SchemaValidationError, match="fqdn"):
        provider.generate_terraform([bad])

    provider.generate_terraform([GOOD])

    text = "".join(p.read_text() for p in (tmp_path / "generated").rglob("*.tf"))
    assert "198.51.100.11" not in text
