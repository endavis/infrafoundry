"""Tests for binding whole-value ``secret://`` URIs in ``cloud_init_extra`` (#1837)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.cloud_init_secrets import bind_extra_secret_uris, restore_secret_exprs
from infrafoundry.core.exceptions import SchemaValidationError
from infrafoundry.core.provider import ResourceConfig

URI = "secret://bitwarden/Automation Key/public_key"
VAR = "secret_bitwarden_automation_key_public_key"


def _vm(extra: Any) -> ResourceConfig:
    return ResourceConfig(
        name="vm-01",
        type="vm",
        provider="proxmox",
        config={"name": "vm-01", "cloud_init_extra": extra},
    )


def _extra(content: str) -> dict[str, Any]:
    return {"write_files": [{"path": "/x", "content": content}]}


def test_whole_value_becomes_placeholder_and_secret_ref() -> None:
    vm = _vm(_extra(URI))
    extra, exprs = bind_extra_secret_uris(vm)
    assert extra is not None
    (placeholder,) = exprs
    assert extra["write_files"][0]["content"] == placeholder
    assert exprs[placeholder] == f"jsonencode(var.{VAR})"
    assert vm.config["terraform_secrets"] == [URI]


def test_trailing_newline_gives_join_expression() -> None:
    _, exprs = bind_extra_secret_uris(_vm(_extra(URI + "\n")))
    assert list(exprs.values()) == [f'jsonencode(join("", [var.{VAR}, "\\n"]))']


def test_uri_inside_longer_string_is_left_alone() -> None:
    vm = _vm(_extra("x " + URI))
    extra, exprs = bind_extra_secret_uris(vm)
    assert exprs == {}
    assert extra == _extra("x " + URI)
    assert "terraform_secrets" not in vm.config


def test_dict_keys_are_left_alone() -> None:
    extra, exprs = bind_extra_secret_uris(_vm({URI: "value"}))
    assert exprs == {}
    assert extra == {URI: "value"}


def test_original_extra_is_unchanged_and_second_run_does_not_duplicate() -> None:
    vm = _vm(_extra(URI))
    bind_extra_secret_uris(vm)
    bind_extra_secret_uris(vm)
    assert vm.config["cloud_init_extra"] == _extra(URI)
    assert vm.config["terraform_secrets"] == [URI]


def test_existing_terraform_secrets_are_kept() -> None:
    vm = _vm(_extra(URI))
    vm.config["terraform_secrets"] = ["db.password"]
    bind_extra_secret_uris(vm)
    assert vm.config["terraform_secrets"] == ["db.password", URI]


def test_no_extra_returns_none() -> None:
    vm = ResourceConfig(name="v", type="vm", provider="proxmox", config={})
    assert bind_extra_secret_uris(vm) == (None, {})


def test_malformed_uri_names_the_resource() -> None:
    with pytest.raises(SchemaValidationError, match="vm-01"):
        bind_extra_secret_uris(_vm(_extra("secret://bitwarden")))


def test_restore_replaces_placeholder_even_when_quoted() -> None:
    placeholder = "__infrafoundry_secret_ref_0__"
    text = f"a: {placeholder}\nb: '{placeholder.replace('0', '1')}'\n"
    out = restore_secret_exprs(text, {placeholder: "E0", placeholder.replace("0", "1"): "E1"})
    assert out == "a: ${E0}\nb: ${E1}\n"


def test_restore_raises_on_missing_placeholder() -> None:
    with pytest.raises(ValueError, match="0 times"):
        restore_secret_exprs("nothing", {"__infrafoundry_secret_ref_0__": "E"})
