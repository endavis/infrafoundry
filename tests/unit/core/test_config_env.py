"""Tests for the config repository ``infrafoundry.env`` reader."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from infrafoundry.core.config_env import (
    apply_age_key_default,
    is_allowed_key,
    load_config_env,
    parse_config_env,
)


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

    @pytest.mark.parametrize(
        "line",
        [" INDENTED=1", "\tINDENTED=1", "KEY =1", "KEY\t=1", "KEY =", "KEY\n=1"],
    )
    def test_whitespace_around_key_rejected_like_the_loader(self, line: str) -> None:
        assert parse_config_env(line + "\n") == {}

    def test_whitespace_in_value_kept(self) -> None:
        assert parse_config_env("INFRAFOUNDRY_A= x \n") == {"INFRAFOUNDRY_A": " x "}

    def test_only_newline_splits_lines(self) -> None:
        text = "INFRAFOUNDRY_A=1\x0bINFRAFOUNDRY_B=2\x85\u2028x\rINFRAFOUNDRY_C=3\n"
        assert parse_config_env(text) == {
            "INFRAFOUNDRY_A": "1\x0bINFRAFOUNDRY_B=2\x85\u2028x\rINFRAFOUNDRY_C=3"
        }

    def test_empty_value_and_last_line_without_newline(self) -> None:
        assert parse_config_env("INFRAFOUNDRY_A=\nINFRAFOUNDRY_B=2") == {
            "INFRAFOUNDRY_A": "",
            "INFRAFOUNDRY_B": "2",
        }

    def test_lone_quote_value_is_empty(self) -> None:
        assert parse_config_env('INFRAFOUNDRY_A="\n') == {"INFRAFOUNDRY_A": ""}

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

    def test_crlf_only_one_carriage_return_dropped(self) -> None:
        assert parse_config_env("INFRAFOUNDRY_A=1\r\r\n") == {"INFRAFOUNDRY_A": "1\r"}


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

    def test_crlf_file_applied_without_carriage_returns(self, tmp_path: Path) -> None:
        (tmp_path / "infrafoundry.env").write_bytes(b"INFRAFOUNDRY_A=1\r\nINFRAFOUNDRY_B=2\r\n")
        environ: dict[str, str] = {}
        load_config_env(tmp_path, environ)
        assert environ == {"INFRAFOUNDRY_A": "1", "INFRAFOUNDRY_B": "2"}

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


@pytest.mark.unit
class TestApplyAgeKeyDefault:
    """``apply_age_key_default`` mirrors the .envrc default."""

    @staticmethod
    def _repo(tmp_path: Path, *, key: bool = True) -> Path:
        repo = tmp_path / "repo"
        (repo / "secrets").mkdir(parents=True)
        if key:
            (repo / "secrets" / "age.key").write_text("key")
        return repo

    def test_unset_with_file_applies(self, tmp_path: Path) -> None:
        repo = self._repo(tmp_path)
        env: dict[str, str] = {}
        expected = repo / "secrets" / "age.key"
        assert apply_age_key_default(repo, env) == expected
        assert env["SOPS_AGE_KEY_FILE"] == str(expected)

    def test_preset_unchanged(self, tmp_path: Path) -> None:
        repo = self._repo(tmp_path)
        env = {"SOPS_AGE_KEY_FILE": "preset"}
        assert apply_age_key_default(repo, env) is None
        assert env["SOPS_AGE_KEY_FILE"] == "preset"

    def test_empty_counts_as_unset(self, tmp_path: Path) -> None:
        repo = self._repo(tmp_path)
        env = {"SOPS_AGE_KEY_FILE": ""}
        assert apply_age_key_default(repo, env) == repo / "secrets" / "age.key"
        assert env["SOPS_AGE_KEY_FILE"] == str(repo / "secrets" / "age.key")

    def test_no_file_unchanged(self, tmp_path: Path) -> None:
        env: dict[str, str] = {}
        assert apply_age_key_default(self._repo(tmp_path, key=False), env) is None
        assert env == {}

    def test_directory_ignored(self, tmp_path: Path) -> None:
        repo = self._repo(tmp_path, key=False)
        (repo / "secrets" / "age.key").mkdir()
        env: dict[str, str] = {}
        assert apply_age_key_default(repo, env) is None
        assert env == {}

    def test_relative_repo_made_absolute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._repo(tmp_path)
        monkeypatch.chdir(tmp_path)
        env: dict[str, str] = {}
        applied = apply_age_key_default(Path("repo"), env)
        expected = (tmp_path / "repo" / "secrets" / "age.key").absolute()
        assert applied == expected
        assert env["SOPS_AGE_KEY_FILE"] == str(expected)

    def test_allowed_in_config_env_file(self, tmp_path: Path) -> None:
        assert is_allowed_key("SOPS_AGE_KEY_FILE")
        repo = tmp_path / "repo"
        repo.mkdir()
        (repo / "infrafoundry.env").write_text("SOPS_AGE_KEY_FILE=custom.key\n")
        env: dict[str, str] = {}
        result = load_config_env(repo, env)
        assert env == {"SOPS_AGE_KEY_FILE": "custom.key"}
        assert result.unknown == []
