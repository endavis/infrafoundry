"""Tests for the reload ledger against a real temporary SQLite database (#2033)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from infrafoundry.core.state import StateManager


@pytest.fixture
def manager(tmp_path: Path) -> Iterator[StateManager]:
    """A StateManager on its own SQLite file."""
    mgr = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    mgr.initialize()
    yield mgr
    mgr.cleanup()


def test_pending_then_done_then_pending_again(manager: StateManager) -> None:
    dep = manager.create_deployment("dev", "apply")
    manager.record_reload_pending(dep, "fw-prod", "kea_reconfigure")
    manager.record_reload_pending(dep, "fw-prod", "unbound_reconfigure")
    assert manager.get_pending_reloads("dev", "fw-prod") == [
        "kea_reconfigure",
        "unbound_reconfigure",
    ]

    manager.record_reload_done(dep, "fw-prod", "kea_reconfigure")
    assert manager.get_pending_reloads("dev", "fw-prod") == ["unbound_reconfigure"]

    manager.record_reload_pending(dep, "fw-prod", "kea_reconfigure")
    assert "kea_reconfigure" in manager.get_pending_reloads("dev", "fw-prod")


def test_isolated_by_provider_instance_and_environment(manager: StateManager) -> None:
    dev = manager.create_deployment("dev", "apply")
    prod = manager.create_deployment("prod", "apply")
    manager.record_reload_pending(dev, "fw-prod", "kea_reconfigure")
    manager.record_reload_pending(prod, "fw-prod", "unbound_reconfigure")

    assert manager.get_pending_reloads("dev", "fw-prod") == ["kea_reconfigure"]
    assert manager.get_pending_reloads("dev", "fw-test") == []
    assert manager.get_pending_reloads("prod", "fw-prod") == ["unbound_reconfigure"]


def test_does_not_mix_with_the_on_create_ledger(manager: StateManager) -> None:
    dep = manager.create_deployment("dev", "apply")
    manager.record_pending_on_create(dep, "fw-prod", "kea_reconfigure", "resource")
    manager.record_reload_pending(dep, "fw-prod", "kea_reconfigure")
    manager.record_reload_done(dep, "fw-prod", "kea_reconfigure")

    assert manager.get_pending_reloads("dev", "fw-prod") == []
    assert [p.name for p in manager.get_pending_on_create("dev")] == ["kea_reconfigure"]
