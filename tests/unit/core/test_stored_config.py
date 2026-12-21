"""Tests for the config stored in a state row (#2088)."""

from __future__ import annotations

import base64
import copy
import json
from typing import Any
from urllib.parse import quote

from infrafoundry.core.plan_details import SECRET_NAME
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.stored_config import (
    KEPT_FIELDS,
    PACKAGE_SECRET_MARKER,
    stored_config,
)

M = PACKAGE_SECRET_MARKER
SECRET = "correct-horse-battery"


def _res(
    config: dict[str, Any],
    secrets: dict[str, Any] | None = None,
    variables: dict[str, Any] | None = None,
) -> ResourceConfig:
    return ResourceConfig(
        name="r",
        type="t",
        provider="p",
        config=config,
        package_secrets=secrets,
        package_variables=variables,
    )


def test_no_secrets_returns_same_object() -> None:
    for res in (_res({"a": SECRET}), _res({"a": SECRET}, {})):
        assert stored_config(res) is res.config


def test_only_reserved_keys_returns_same_object() -> None:
    res = _res({"a": SECRET}, {"ssh_host_keys": {"x": SECRET}, "acme_certificates": SECRET})
    assert stored_config(res) is res.config


def test_whole_leaf_replaced_when_equal_or_contained() -> None:
    res = _res(
        {"a": SECRET, "b": f"export X={SECRET}", "c": "plain"},
        {"token_value": SECRET},
    )
    assert stored_config(res) == {"a": M, "b": M, "c": "plain"}


def test_nested_dict_and_list() -> None:
    res = _res({"x": {"y": [SECRET, "ok", {"z": f"a {SECRET} b"}]}}, {"k": SECRET})
    assert stored_config(res) == {"x": {"y": [M, "ok", {"z": M}]}}


def test_encoded_forms() -> None:
    value = 'pa"ss word/+=1234'
    raw_b64 = base64.b64encode(b"user:" + value.encode()).decode()
    res = _res(
        {
            "json": json.dumps({"v": value}),
            "url": f"?p={quote(value, safe='')}",
            "ml": 'line1\n    pa"ss\n  word/+=1234',
            "b64": raw_b64,
            "other": "nothing here",
        },
        {"k": value},
    )
    out = stored_config(res)
    assert out["other"] == "nothing here"
    assert {out[k] for k in ("json", "url", "ml", "b64")} == {M}


def test_short_value_only_in_secret_named_fields() -> None:
    res = _res(
        {"password": "abc", "note": "abc", "word": "abcdef", "nested": {"api_key": "x-abc-y"}},
        {"k": "abc"},
    )
    assert stored_config(res) == {
        "password": M,
        "note": "abc",
        "word": "abcdef",
        "nested": {"api_key": M},
    }


def test_numeric_value_in_secret_named_field_only() -> None:
    res = _res({"password": 123456, "count": 123456, "pin": {"passwd": 123456}}, {"k": 123456})
    assert stored_config(res) == {"password": M, "count": 123456, "pin": {"passwd": M}}


def test_extra_secret_names_inherit_to_nested_values() -> None:
    res = _res(
        {"stringData": {"a": "abc"}, "username": "abc", "db_pass": "abc", "other": "abc"},
        {"k": "abc"},
    )
    assert stored_config(res) == {
        "stringData": {"a": M},
        "username": M,
        "db_pass": M,
        "other": "abc",
    }


def test_references_and_addresses_stay() -> None:
    secrets = {
        "a": "192.0.2.10",
        "b": "198.51.100.0/24",
        "c": "02:00:00:00:00:01",
        "d": "https://example.com",
        "e": "secret://vault/item",
        "f": True,
    }
    config = {
        "x": "192.0.2.10",
        "y": "198.51.100.0/24",
        "z": "02:00:00:00:00:01",
        "u": "https://example.com",
        "r": "secret://vault/item",
        "p": "package.token",
        "flag": True,
        "msg": "host 192.0.2.10 up",
    }
    assert stored_config(_res(config, secrets)) == config


def test_secret_referencing_variable_matches_resolved_form() -> None:
    res = _res(
        {"a": f"value {SECRET}"},
        {"token": "{{ other }}"},
        {"token": SECRET},
    )
    assert stored_config(res) == {"a": M}


def test_kept_fields_stay_whole() -> None:
    res = _res({"name": SECRET, "hosts": [SECRET], "other": SECRET}, {"k": SECRET})
    assert stored_config(res) == {"name": SECRET, "hosts": [SECRET], "other": M}


def test_secret_named_field_inside_a_kept_field_is_replaced() -> None:
    config = {"clients": [{"address": "192.0.2.10", "password": "abc", "note": SECRET}]}
    assert stored_config(_res(config, {"k": SECRET, "p": "abc"})) == {
        "clients": [{"address": "192.0.2.10", "password": M, "note": SECRET}]
    }


def test_url_with_credentials_is_not_an_address() -> None:
    url = "https://user:example-pass@example.com"
    assert stored_config(_res({"endpoint": url}, {"k": url})) == {"endpoint": M}


def test_live_config_is_not_mutated() -> None:
    res = _res({"a": SECRET, "n": {"b": [SECRET]}}, {"k": SECRET})
    before = copy.deepcopy(res)
    stored_config(res)
    assert res == before
    assert res.config["a"] == SECRET


def test_no_kept_field_is_secret_named() -> None:
    assert [f for f in KEPT_FIELDS if SECRET_NAME.search(f)] == []
