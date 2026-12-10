"""ConfigManager warns once about the deprecated ``notifications:`` block (#1895)."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from infrafoundry.core.config.config_manager import ConfigManager
from infrafoundry.core.config.deprecated_settings import NOTIFICATIONS_DEPRECATION

_BLOCK = (
    "notifications:\n  channels:\n    - name: ops\n      type: webhook\n"
    "      config:\n        url: https://hooks.example.com/x\n"
)


def _write_env(base: Path, env: str, extra: str = "") -> None:
    env_dir = base / env
    env_dir.mkdir(parents=True, exist_ok=True)
    (env_dir / "settings.yaml").write_text(f"name: {env}\n{extra}")


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if NOTIFICATIONS_DEPRECATION in r.getMessage()]


def test_warns_once_across_two_loads(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    _write_env(tmp_path, "fw-prod", _BLOCK)
    manager = ConfigManager(tmp_path)
    with caplog.at_level(logging.WARNING):
        manager.load_environment("fw-prod")
        manager.load_environment("fw-prod")
    messages = _warnings(caplog)
    assert len(messages) == 1
    assert "fw-prod" in messages[0]


def test_no_warning_without_the_block(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    _write_env(tmp_path, "fw-prod")
    with caplog.at_level(logging.WARNING):
        ConfigManager(tmp_path).load_environment("fw-prod")
    assert _warnings(caplog) == []


def test_config_still_loads_with_the_block(tmp_path: Path) -> None:
    _write_env(tmp_path, "fw-prod", _BLOCK)
    env_config = ConfigManager(tmp_path).load_environment("fw-prod")
    assert env_config.notifications is not None
    assert env_config.notifications.channels[0].name == "ops"
