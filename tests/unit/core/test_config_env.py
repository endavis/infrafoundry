"""Tests for the config repository ``infrafoundry.env`` reader."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from infrafoundry.core.config_env import is_allowed_key, load_config_env, parse_config_env


@pytest.mark.unit
class TestParseConfigEnv:
    """Parser rules mirror the .envrc loader."""

    def test_comments_blanks_and_lines_without_equals_skipped(self) -> None:
        text = "# comment\n\nnot a pair\nINFRAFOUNDRY_A=1\n"
        assert parse_config_env(text) == {"INFRAFOUNDRY_A": "1"}

    def test_comment_with_equals_is_not_a_key(self) -> None:
        assert parse_config_env("# INFRAFOUNDRY_A=1\n") == {}

    @pytest.mark.parametrize("line", ["lower=1", "1ABC=1", "A-B=1", "A B=1", "=1"])
    def test_malformed_keys_skipped(self, line: str) -> None:
        assert parse_config_env(line) == {}

    def test_split_on_first_equals(self) -> None:
        text = "INFRAFOUNDRY_STATE_CONNECTION=postgresql://u:p=q@db.example.com/s\n"
        assert parse_config_env(text) == {
            "INFRAFOUNDRY_STATE_CONNECTION": "postgresql://u:p=q@db.example.com/s"
        }

    def test_surrounding_double_quotes_stripped(self) -> None:
        assert parse_config_env('INFRAFOUNDRY_A="x y"\n') == {"INFRAFOUNDRY_A": "x y"}

    def test_single_quotes_kept_literal(self) -> None:
        assert parse_config_env("INFRAFOUNDRY_A='x'\n") == {"INFRAFOUNDRY_A": "'x'"}

    def test_only_one_quote_stripped_per_end(self) -> None:
        assert parse_config_env('INFRAFOUNDRY_A=""x""\n') == {"INFRAFOUNDRY_A": '"x"'}

    def test_values_are_literal(self) -> None:
        text = "INFRAFOUNDRY_A=$HOME/$(id)`id`\n"
        assert parse_config_env(text) == {"INFRAFOUNDRY_A": "$HOME/$(id)`id`"}

    def test_first_duplicate_wins(self) -> None:
        assert parse_config_env("INFRAFOUNDRY_A=1\nINFRAFOUNDRY_A=2\n") == {"INFRAFOUNDRY_A": "1"}

    def test_crlf_line_endings(self) -> None:
        assert parse_config_env('INFRAFOUNDRY_A=1\r\nINFRAFOUNDRY_B="2"\r\n') == {
            "INFRAFOUNDRY_A": "1",
            "INFRAFOUNDRY_B": "2",
        }


@pytest.mark.unit
class TestIsAllowedKey:
    """Allow-list."""

    @pytest.mark.parametrize(
        "key", ["INFRAFOUNDRY_LOG_LEVEL", "ANSIBLE_HOST_KEY_CHECKING", "OPNSENSE_VERIFY_SSL"]
    )
    def test_allowed(self, key: str) -> None:
        assert is_allowed_key(key)

    @pytest.mark.parametrize("key", ["PATH", "LD_PRELOAD", "AWS_SECRET_ACCESS_KEY"])
    def test_not_allowed(self, key: str) -> None:
        assert not is_allowed_key(key)


@pytest.mark.unit
class TestLoadConfigEnv:
    """Loader behavior against a scratch environment mapping."""

    def test_missing_file(self, tmp_path: Path) -> None:
        env: dict[str, str] = {}
        result = load_config_env(tmp_path, env)
        assert not result.exists
        assert env == {}

    def test_allowed_keys_applied(self, tmp_path: Path) -> None:
        (tmp_path / "infrafoundry.env").write_text(
            "INFRAFOUNDRY_LOG_LEVEL=DEBUG\nOPNSENSE_VERIFY_SSL=false\n"
        )
        env: dict[str, str] = {}
        result = load_config_env(tmp_path, env)
        assert env == {"INFRAFOUNDRY_LOG_LEVEL": "DEBUG", "OPNSENSE_VERIFY_SSL": "false"}
        assert sorted(result.applied) == ["INFRAFOUNDRY_LOG_LEVEL", "OPNSENSE_VERIFY_SSL"]

    def test_preset_key_wins(self, tmp_path: Path) -> None:
        (tmp_path / "infrafoundry.env").write_text("INFRAFOUNDRY_LOG_LEVEL=DEBUG\n")
        env = {"INFRAFOUNDRY_LOG_LEVEL": "INFO"}
        result = load_config_env(tmp_path, env)
        assert env["INFRAFOUNDRY_LOG_LEVEL"] == "INFO"
        assert result.already_set == ["INFRAFOUNDRY_LOG_LEVEL"]
        assert result.applied == []

    def test_unknown_key_warns_and_is_not_applied(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        (tmp_path / "infrafoundry.env").write_text("LD_PRELOAD=x\nINFRAFOUNDRY_A=1\n")
        env: dict[str, str] = {}
        with caplog.at_level(logging.WARNING):
            result = load_config_env(tmp_path, env)
        assert "LD_PRELOAD" not in env
        assert result.unknown == ["LD_PRELOAD"]
        assert "LD_PRELOAD" in caplog.text

    def test_unreadable_file(self, tmp_path: Path) -> None:
        (tmp_path / "infrafoundry.env").write_bytes(b"\xff\xfe\x00bad")
        env: dict[str, str] = {}
        result = load_config_env(tmp_path, env)
        assert result.exists
        assert result.error is not None
        assert env == {}
