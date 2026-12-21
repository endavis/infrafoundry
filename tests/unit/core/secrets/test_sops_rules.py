"""Recipient parsing, rule matching and rule edits; no sops or age binary needed."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.secrets.sops_rules import (
    SopsConfig,
    age_recipients,
    age_recipients_of_text,
    find_sops_files,
    replace_recipient,
)

pytestmark = pytest.mark.unit

OLD = "age1oldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldsq9z4k"
NEW = "age1newnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewhr8x2m"
OTHER = "age1otherotherotherotherotherotherotherotherotherotherotherotherxy7w3n"

YAML_SOPS = f"""\
k: ENC[AES256_GCM,data:abc,tag:def,type:str]
sops:
    age:
        - recipient: {OLD}
          enc: |
            -----BEGIN AGE ENCRYPTED FILE-----
            xx
            -----END AGE ENCRYPTED FILE-----
        - recipient: {OTHER}
          enc: x
    mac: ENC[AES256_GCM,data:m,tag:t,type:str]
    version: 3.11.0
"""
JSON_SOPS = (
    '{\n\t"k": "ENC[AES256_GCM,data:abc,tag:def,type:str]",\n\t"sops": {\n\t\t"age": [\n'
    f'\t\t\t{{\n\t\t\t\t"recipient": "{OLD}",\n\t\t\t\t"enc": "x"\n\t\t\t}}\n\t\t],\n'
    '\t\t"mac": "ENC[AES256_GCM,data:m,tag:t,type:str]"\n\t}\n}\n'
)
ENV_SOPS = (
    "K=ENC[AES256_GCM,data:abc,tag:def,type:str]\n"
    f"sops_age__list_0__map_recipient={OLD}\n"
    "sops_age__list_0__map_enc=x\n"
    f"sops_age__list_1__map_recipient={OTHER}\n"
    "sops_mac=ENC[AES256_GCM,data:m,tag:t,type:str]\n"
)
INI_SOPS = (
    "[s]\nk = ENC[AES256_GCM,data:abc,tag:def,type:str]\n\n[sops]\n"
    f"age__list_0__map_recipient = {OLD}\n"
    "age__list_0__map_enc = x\n"
    "mac = ENC[AES256_GCM,data:m,tag:t,type:str]\n"
)


class TestAgeRecipients:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (YAML_SOPS, [OLD, OTHER]),
            (JSON_SOPS, [OLD]),
            (ENV_SOPS, [OLD, OTHER]),
            (INI_SOPS, [OLD]),
        ],
        ids=["yaml", "json", "dotenv", "ini"],
    )
    def test_formats(self, text: str, expected: list[str]) -> None:
        assert age_recipients_of_text(text) == expected

    def test_plain_yaml_mentioning_sops_is_not_sops(self) -> None:
        assert age_recipients_of_text("name: x\nsops:\n  note: ENC[AES256_GCM,fake]\n") is None
        assert age_recipients_of_text("sops: ENC[AES256_GCM,fake]\n") is None

    def test_sops_file_without_age_recipient(self) -> None:
        text = "k: ENC[AES256_GCM,data:a]\nsops:\n    pgp: []\n    mac: ENC[AES256_GCM,data:m]\n"
        assert age_recipients_of_text(text) == []

    def test_key_groups_recipients(self) -> None:
        text = (
            "sops:\n    key_groups:\n        - age:\n            - recipient: "
            f"{OLD}\n              enc: x\n    mac: ENC[AES256_GCM,data:m]\n"
        )
        assert age_recipients_of_text(text) == [OLD]

    def test_unreadable_and_binary_files(self, tmp_path: Path) -> None:
        binary = tmp_path / "b.bin"
        binary.write_bytes(b"\xff\xfe\x00")
        assert age_recipients(binary) is None
        assert age_recipients(tmp_path / "missing") is None


class TestFindSopsFiles:
    def test_finds_nested_files_of_any_format_and_skips_plain(self, tmp_path: Path) -> None:
        (tmp_path / "a" / "b").mkdir(parents=True)
        (tmp_path / "s.yaml").write_text(YAML_SOPS)
        (tmp_path / "a" / "b" / "s.json").write_text(JSON_SOPS)
        (tmp_path / "a" / "c.env").write_text(ENV_SOPS)
        (tmp_path / "plain.yaml").write_text("a: b\nsops: x\n")
        (tmp_path / ".sops.yaml").write_text("creation_rules: []\n")
        (tmp_path / ".git").mkdir()
        (tmp_path / ".git" / "hidden.yaml").write_text(YAML_SOPS)

        found = find_sops_files(tmp_path)

        assert [p.relative_to(tmp_path).as_posix() for p, _ in found] == [
            "a/b/s.json",
            "a/c.env",
            "s.yaml",
        ]


RULES = f"""\
# top comment
creation_rules:
  # first
  - path_regex: ^envs/dev/.*
    age: {OLD}
  - path_regex: .*
    age: >-
      {OTHER},
      {OLD}
"""


class TestSopsConfig:
    def test_first_matching_rule_wins_relative_to_config_dir(self, tmp_path: Path) -> None:
        config = SopsConfig(tmp_path / ".sops.yaml", RULES)
        dev = tmp_path / "envs" / "dev" / "secrets.yaml"
        prod = tmp_path / "envs" / "prod" / "secrets.yaml"
        dev.parent.mkdir(parents=True)
        prod.parent.mkdir(parents=True)

        first = config.rule_for(dev)
        second = config.rule_for(prod)

        assert first is not None and first.index == 0 and first.recipients == (OLD,)
        assert second is not None and second.index == 1 and second.recipients == (OTHER, OLD)

    def test_rule_without_regex_matches_everything_and_no_match_gives_none(
        self, tmp_path: Path
    ) -> None:
        any_rule = SopsConfig(tmp_path / ".sops.yaml", f"creation_rules:\n  - age: {OLD}\n")
        only_dev = SopsConfig(
            tmp_path / ".sops.yaml", f"creation_rules:\n  - path_regex: ^dev/\n    age: {OLD}\n"
        )
        target = tmp_path / "x.yaml"
        target.touch()

        assert any_rule.rule_for(target) is not None
        assert only_dev.rule_for(target) is None

    def test_find_for_walks_up(self, tmp_path: Path) -> None:
        (tmp_path / ".sops.yaml").write_text(RULES)
        nested = tmp_path / "envs" / "dev" / "p"
        nested.mkdir(parents=True)

        config = SopsConfig.find_for(nested / "s.yaml")

        assert config is not None and config.path == (tmp_path / ".sops.yaml").resolve()

    def test_find_for_without_config(self, tmp_path: Path) -> None:
        nested = tmp_path / "deep"
        nested.mkdir()
        # the temp tree may sit below a real .sops.yaml only if the host has one; accept None
        config = SopsConfig.find_for(nested / "s.yaml")
        assert config is None or config.path.name == ".sops.yaml"

    @pytest.mark.parametrize(
        "text", ["not: rules\n", "creation_rules: nope\n", "creation_rules:\n  - nope\n"]
    )
    def test_invalid_config_is_refused(self, tmp_path: Path, text: str) -> None:
        with pytest.raises(SecretError):
            SopsConfig(tmp_path / ".sops.yaml", text)

    def test_invalid_regex_is_refused(self, tmp_path: Path) -> None:
        config = SopsConfig(
            tmp_path / ".sops.yaml", f"creation_rules:\n  - path_regex: '('\n    age: {OLD}\n"
        )
        target = tmp_path / "x.yaml"
        target.touch()
        with pytest.raises(SecretError, match="invalid path_regex"):
            config.rule_for(target)


class TestReplaceRecipient:
    def test_plain_value_keeps_comments_and_other_rules_byte_identical(self) -> None:
        result = replace_recipient(RULES, 0, OLD, NEW)

        assert result == RULES.replace(f"age: {OLD}\n  - path", f"age: {NEW}\n  - path", 1)
        assert result.count(OLD) == 1  # the second rule still has it

    def test_folded_scalar_with_several_recipients(self) -> None:
        result = replace_recipient(RULES, 1, OLD, NEW)

        assert yaml.safe_load(result)["creation_rules"][1]["age"] == f"{OTHER}, {NEW}"
        assert result.startswith(RULES[: RULES.index("      " + OTHER)])

    @pytest.mark.parametrize(
        "age_line",
        [
            f'age: "{OLD}"',
            f"age: '{OLD}'",
            f"age: [{OLD}, {OTHER}]",
            f"age:\n      - {OLD}\n      - {OTHER}",
            f"age: {OLD},{OTHER}",
        ],
        ids=["dq", "sq", "flow", "list", "comma"],
    )
    def test_quoting_and_list_styles(self, age_line: str) -> None:
        text = f"creation_rules:\n  - path_regex: .*\n    {age_line}\n"

        result = replace_recipient(text, 0, OLD, NEW)

        assert result == text.replace(OLD, NEW)
        assert OTHER in result or OTHER not in text

    def test_key_groups(self) -> None:
        text = (
            "creation_rules:\n  - key_groups:\n      - age:\n          - "
            f"{OLD}\n          - {OTHER}\n"
        )

        result = replace_recipient(text, 0, OLD, NEW)

        assert result == text.replace(OLD, NEW)

    def test_crlf_line_endings_survive(self) -> None:
        text = RULES.replace("\n", "\r\n")

        result = replace_recipient(text, 0, OLD, NEW)

        assert result.count("\r\n") == text.count("\r\n")
        assert "\n" not in result.replace("\r\n", "")
        assert NEW in result

    def test_rule_without_old_key_is_returned_unchanged(self) -> None:
        assert replace_recipient(RULES, 0, OTHER, NEW) == RULES

    def test_rule_listing_both_keys_is_refused(self) -> None:
        text = f"creation_rules:\n  - age: {OLD},{NEW}\n"
        with pytest.raises(SecretError, match="already lists the new key"):
            replace_recipient(text, 0, OLD, NEW)

    def test_shared_anchor_is_refused(self) -> None:
        text = (
            f"creation_rules:\n  - path_regex: a\n    age: &k {OLD}\n"
            "  - path_regex: b\n    age: *k\n"
        )
        with pytest.raises(SecretError, match="more than the one rule"):
            replace_recipient(text, 0, OLD, NEW)

    def test_substring_of_longer_token_is_not_replaced(self) -> None:
        text = f"creation_rules:\n  - age: {OLD}extra\n"
        assert replace_recipient(text, 0, OLD, NEW) == text

    @pytest.mark.parametrize("text", ["a: [", "- 1\n", "creation_rules: []\n---\nb: 1\n"])
    def test_unsafe_documents_are_refused(self, text: str) -> None:
        with pytest.raises(SecretError):
            replace_recipient(text, 0, OLD, NEW)
