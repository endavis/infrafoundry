"""``provider kubernetes restore`` reads no secret-backend host keys (#1984)."""

from __future__ import annotations

import pytest

from infrafoundry.core.config.host_key_scope import HostKeyScope, active_host_key_scope

from .test_restore_cli_1749 import Harness

pytestmark = pytest.mark.unit


def test_the_restore_loads_resources_under_a_kubernetes_scope() -> None:
    harness = Harness()
    seen: list[HostKeyScope | None] = []
    manager = harness.orchestrator.config_manager
    resources = harness.resources

    def load(env: str) -> list[object]:
        seen.append(active_host_key_scope())
        return list(resources)

    manager.get_all_resources_all_providers.side_effect = load

    result = harness.run("--dry-run")

    assert result.exit_code == 0, result.output
    assert seen
    assert all(scope == HostKeyScope(providers=frozenset({"kubernetes"})) for scope in seen)
    assert active_host_key_scope() is None
