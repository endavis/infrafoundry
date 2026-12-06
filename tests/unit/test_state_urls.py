"""Tests for rendering state connection strings for display."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from sqlalchemy import create_engine as real_create_engine
from sqlalchemy.engine import make_url

from infrafoundry.core.state import state_manager
from infrafoundry.core.state.urls import UNPARSABLE_PLACEHOLDER, display_url


def test_display_url_masks_password() -> None:
    out = display_url("postgresql+psycopg://user:s3cret@db.example.com/x")
    assert "s3cret" not in out
    assert out == "postgresql+psycopg://user:***@db.example.com/x"


def test_display_url_accepts_url_object() -> None:
    out = display_url(make_url("postgresql+psycopg://user:s3cret@db.example.com/x"))
    assert "s3cret" not in out
    assert "***" in out


def test_display_url_without_credentials_unchanged() -> None:
    assert display_url("postgresql+psycopg://db.example.com/x") == (
        "postgresql+psycopg://db.example.com/x"
    )


def test_display_url_sqlite_path_unchanged() -> None:
    assert display_url("sqlite:////var/lib/state.db") == "sqlite:////var/lib/state.db"


def test_display_url_unparsable_gives_placeholder() -> None:
    assert display_url("not a url s3cret") == UNPARSABLE_PLACEHOLDER


def test_state_manager_logs_masked_connection(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake(*args: Any, **kwargs: Any) -> Any:
        return real_create_engine("sqlite://")

    monkeypatch.setattr(state_manager, "create_engine", fake)
    with caplog.at_level(logging.DEBUG):
        state_manager.StateManager("postgresql+psycopg://user:s3cret@db.example.com/x")
    assert "s3cret" not in caplog.text
    assert "***" in caplog.text
