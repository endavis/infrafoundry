"""Tests for ``Orchestrator.health_context`` (#1755)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from infrafoundry.core.orchestrator import Orchestrator


class _Provider:
    def __init__(self) -> None:
        self.env: str | None = None

    def set_environment(self, env_name: str) -> None:
        self.env = env_name


def test_health_context_maps_loaded_providers_to_their_resources() -> None:
    fw = _Provider()
    orch: Any = MagicMock()
    orch.providers = {"fw-prod": fw}
    orch.config_manager.load_environment.return_value = SimpleNamespace(name="cfg")
    resources = [SimpleNamespace(name="r1")]
    orch._load_resources.return_value = ([], {"fw-prod": resources, "missing": [object()]})

    ctx = Orchestrator.health_context(orch, "prod")

    assert ctx.env_name == "prod"
    assert ctx.env_config.name == "cfg"
    assert dict(ctx.providers) == {"fw-prod": (fw, resources)}
    assert fw.env == "prod"
