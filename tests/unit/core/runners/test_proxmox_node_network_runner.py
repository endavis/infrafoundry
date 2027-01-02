"""The ``proxmox_node_network`` runner and the provider hooks behind it (#2186)."""

from __future__ import annotations

from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from rich.console import Console

from infrafoundry.core.exceptions import ConfigurationError, SchemaValidationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.proxmox_node_network_runner import ProxmoxNodeNetworkRunner
from infrafoundry.providers.proxmox import ProxmoxProvider
from tests.helpers.fake_proxmox_network import FakeNetworkClient, resource, vlan_row

pytestmark = pytest.mark.unit

GOOD = resource("storage", node="pve1", interface="vmbr0.70", address="203.0.113.11/24")


@pytest.fixture
def client() -> FakeNetworkClient:
    return FakeNetworkClient()


@pytest.fixture
def declared() -> list[ResourceConfig]:
    return [GOOD]


@pytest.fixture
def provider(
    tmp_path: Path, client: FakeNetworkClient, declared: list[ResourceConfig]
) -> Iterator[ProxmoxProvider]:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    with (
        patch.object(ProxmoxNodeNetworkRunner, "_load_resources", return_value=declared),
        patch.object(ProxmoxProvider, "_api_client", return_value=client),
    ):
        yield provider


def _runner() -> ProxmoxNodeNetworkRunner:
    return ProxmoxNodeNetworkRunner(Console(file=StringIO()))


def test_other_providers_are_ignored(tmp_path: Path) -> None:
    other: Any = type("Other", (), {"name": "omv"})()

    assert _runner().plan(other)["has_changes"] is False
    assert _runner().apply(other)["success"] is True
    assert _runner().destroy(other)["success"] is True


@pytest.mark.parametrize("declared", [[]])
def test_no_api_call_without_node_vlan(
    provider: ProxmoxProvider, client: FakeNetworkClient
) -> None:
    assert _runner().plan(provider)["success"] is True
    assert _runner().apply(provider)["success"] is True
    assert _runner().destroy(provider)["success"] is True
    assert client.calls == []


def test_plan_and_drift_count_the_changes(provider: ProxmoxProvider) -> None:
    result = _runner().plan(provider)
    drift = _runner().parse_plan_for_drift(result)

    assert result["has_changes"] is True
    assert (drift["to_add"], drift["to_change"], drift["to_destroy"]) == (1, 0, 0)


def test_a_refusal_fails_the_plan_and_the_apply(
    provider: ProxmoxProvider, client: FakeNetworkClient
) -> None:
    del client.live["pve1"]["vmbr0"]

    plan = _runner().plan(provider)
    apply = _runner().apply(provider)

    assert plan["success"] is False
    assert "parent interface" in plan["error"]
    assert apply["success"] is False
    assert "parent interface" in apply["error"]
    assert client.writes == []


@pytest.mark.parametrize("declared", [[]])
def test_a_managed_row_alone_is_deleted_and_released(
    provider: ProxmoxProvider, client: FakeNetworkClient
) -> None:
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))

    result = _runner().apply(provider, managed_resources={"node_vlan": [GOOD]})

    assert result["success"] is True, result.get("error")
    assert result["resources_deleted"] == 1
    assert result["released_resources"] == [{"resource_type": "node_vlan", "name": "storage"}]
    assert [o.action for o in result["resource_outcomes"]] == ["delete"]


def test_destroy_deletes(provider: ProxmoxProvider, client: FakeNetworkClient) -> None:
    client.add("pve1", vlan_row("vmbr0.70", "203.0.113.11/24"))

    result = _runner().destroy(provider)

    assert result["success"] is True, result.get("error")
    assert result["resources_destroyed"] == 1


def test_missing_credentials_fail(tmp_path: Path) -> None:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")

    with (
        patch.object(ProxmoxProvider, "_api_client", return_value=None),
        pytest.raises(ConfigurationError),
    ):
        provider.node_network_plan("test", [GOOD])


def test_an_environment_that_cannot_be_loaded_is_not_read_as_empty(tmp_path: Path) -> None:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("missing")

    result = _runner().plan(provider, managed_resources={"node_vlan": [GOOD]})

    assert result["success"] is False


def test_generate_terraform_checks_node_vlan(tmp_path: Path) -> None:
    provider = ProxmoxProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    bad = resource("bad", node="pve1", interface="vlan70", address="203.0.113.11/24")

    with pytest.raises(SchemaValidationError, match="interface"):
        provider.generate_terraform([bad])

    provider.generate_terraform([GOOD])

    text = "".join(p.read_text() for p in (tmp_path / "generated").rglob("*.tf"))
    assert "vmbr0.70" not in text
