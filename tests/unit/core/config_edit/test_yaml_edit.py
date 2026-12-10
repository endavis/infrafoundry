"""Tests for the comment-preserving YAML span edit."""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from infrafoundry.core.config_edit import ConfigEditError, parse_key_path
from infrafoundry.core.config_edit.yaml_edit import parse_value, set_yaml_text

DOC = """\
# top comment
a:
  b: 1  # keep me
  c: "quoted"
z: last
"""


def test_scalar_edit_keeps_everything_else_byte_identical() -> None:
    new = set_yaml_text(DOC, ["a", "b"], 3)
    assert new == DOC.replace("b: 1 ", "b: 3 ")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("true", True), ("3", 3), ("[a, b]", ["a", "b"]), ("null", None), ("{x: 1}", {"x": 1})],
)
def test_typed_values(raw: str, expected: Any) -> None:
    new = set_yaml_text(DOC, ["a", "b"], parse_value(raw))
    assert yaml.safe_load(new)["a"]["b"] == expected
    assert "# keep me" in new


def test_list_index_and_numeric_keys() -> None:
    text = "items:\n  - name: one\n  - name: two\n1: x\n'2': y\n"
    assert yaml.safe_load(set_yaml_text(text, ["items", "1", "name"], "new"))["items"][1] == {
        "name": "new"
    }
    assert yaml.safe_load(set_yaml_text(text, ["1"], "q"))[1] == "q"
    assert yaml.safe_load(set_yaml_text(text, ["2"], "q"))["2"] == "q"


def test_replaces_block_sequence_and_literal_scalar() -> None:
    text = "k:\n  - a\n  - b\nnext: 1\n"
    new = set_yaml_text(text, ["k"], ["x"])
    assert yaml.safe_load(new) == {"k": ["x"], "next": 1}
    literal = "k: |\n  line\n  more\nnext: 1\n"
    assert yaml.safe_load(set_yaml_text(literal, ["k"], "short")) == {"k": "short", "next": 1}


def test_missing_last_key_is_inserted_at_sibling_indent() -> None:
    new = set_yaml_text(DOC, ["a", "d"], "new")
    assert "  d: new\n" in new
    assert yaml.safe_load(new)["a"]["d"] == "new"
    top = set_yaml_text("a: 1\nb: 2  # c", ["n"], 5)
    assert yaml.safe_load(top) == {"a": 1, "b": 2, "n": 5}
    assert yaml.safe_load(set_yaml_text(DOC, ["a", "true"], 1))["a"]["true"] == 1


@pytest.mark.parametrize(
    ("text", "segments"),
    [
        ("a: 1\n", ["x", "y"]),
        ("a: {b: 1}\n", ["a", "n"]),
        ("a: {}\n", ["a", "n"]),
        ("a: 1\n---\nb: 2\n", ["a"]),
        ("a: &x 1\nb: *x\n", ["b"]),
        ("a: [1]\n", ["a", "n"]),
        ("", ["a"]),
    ],
)
def test_unsafe_edits_are_refused(text: str, segments: list[str]) -> None:
    with pytest.raises(ConfigEditError):
        set_yaml_text(text, segments, 9)


@pytest.mark.parametrize("path", ["a..b", 'a"]', "a b", "", "a.", "a[0]"])
def test_invalid_segments_are_refused(path: str) -> None:
    with pytest.raises(ConfigEditError):
        parse_key_path(path)


def test_valid_path_parses() -> None:
    assert parse_key_path("a.b-c.0_x") == ["a", "b-c", "0_x"]


def test_newline_string_round_trips() -> None:
    new = set_yaml_text(DOC, ["a", "b"], "one\ntwo")
    assert yaml.safe_load(new)["a"]["b"] == "one\ntwo"


def test_invalid_value_yaml_is_refused() -> None:
    with pytest.raises(ConfigEditError):
        parse_value("[unclosed")
