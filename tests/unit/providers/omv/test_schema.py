"""The ``nfs_share`` schema: clients, extra options and resource checks."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.omv.schema import (
    canonical_client,
    check_extra,
    check_resources,
    desired_from_resources,
    live_client,
)

pytestmark = pytest.mark.unit


def _share(name: str = "a", **config: Any) -> ResourceConfig:
    base = {
        "shared_folder": "data",
        "client": "192.0.2.0/24",
        "options": "rw",
        "extra_options": "sync",
    }
    return ResourceConfig(
        name=name, type="nfs_share", provider="omv", config={**base, "name": name, **config}
    )


def _messages(*resources: ResourceConfig) -> str:
    return " ".join(f.message for f in check_resources(list(resources)))


@pytest.mark.parametrize(
    "client", ["192.0.2.0/24", "192.0.2.7", "2001:db8::/64", "2001:db8::7", "0.0.0.0/0"]
)
def test_canonical_clients_pass(client: str) -> None:
    assert canonical_client(client) == client
    assert not _messages(_share(client=client))


@pytest.mark.parametrize(
    ("client", "canonical"),
    [
        ("192.0.2.9/24", "192.0.2.0/24"),
        ("192.0.2.0/255.255.255.0", "192.0.2.0/24"),
        ("192.0.2.7/32", "192.0.2.7"),
        ("2001:db8::7/128", "2001:db8::7"),
        ("2001:DB8:0:0::7", "2001:db8::7"),
    ],
)
def test_non_canonical_clients_name_the_canonical_form(client: str, canonical: str) -> None:
    assert f"use '{canonical}'" in _messages(_share(client=client))


@pytest.mark.parametrize("client", ["*", "nas-a.example.com", "@staff", "fe80::1%eth0", 5])
def test_other_clients_are_rejected(client: Any) -> None:
    assert "must be an IPv4 or IPv6" in _messages(_share(client=client))


@pytest.mark.parametrize(
    ("live", "expected"),
    [
        ("192.0.2.7/32", "192.0.2.7"),
        ("192.0.2.9/24", "192.0.2.0/24"),
        ("*", "*"),
        ("nas-a.example.com", "nas-a.example.com"),
        ("@staff", "@staff"),
    ],
)
def test_live_clients_are_lenient(live: str, expected: str) -> None:
    assert live_client(live) == expected


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"colour": "x"}, "unknown field(s): colour"),
        ({"client": None}, "missing required field(s): client"),
        ({"extra_options": ""}, "missing required field(s): extra_options"),
        ({"extra_options": None}, "missing required field(s): extra_options"),
        ({"shared_folder": 5}, "'shared_folder' must be a string"),
        ({"options": "rw,sync"}, "'options' must be 'ro' or 'rw'"),
        ({"comment": 5}, "'comment' must be a string"),
        ({"extra_options": ["sync"]}, "'extra_options' must be a string"),
    ],
)
def test_bad_fields_fail(config: dict[str, Any], message: str) -> None:
    assert message in _messages(_share(**config))


def test_duplicate_identity_fails() -> None:
    assert "duplicate nfs_share data [192.0.2.0/24]" in _messages(_share("a"), _share("b"))


@pytest.mark.parametrize("text", ["sync", "sync,no_root_squash", "anonuid=1000,sec=sys:krb5"])
def test_extra_options_pass(text: str) -> None:
    check_extra(text)


@pytest.mark.parametrize(
    "text",
    [
        "sync, async",
        "sync,",
        "sync,sync",
        "anonuid=1,anonuid=2",
        "secure,insecure",
        "sync,async",
        "wdelay,no_wdelay",
        "hide,nohide",
        "subtree_check,no_subtree_check",
        "root_squash,no_root_squash",
        "all_squash,no_all_squash",
        "acl,no_acl",
        "secure_locks,insecure_locks",
        "ro",
        "rw",
        "fsid=1",
    ],
)
def test_extra_options_fail(text: str) -> None:
    with pytest.raises(ValueError):
        check_extra(text)


def test_desired_keeps_order_and_unmanaged_comment() -> None:
    (obj,) = desired_from_resources([_share(extra_options="sync,no_subtree_check")])
    assert obj.extra_options == ("sync", "no_subtree_check")
    assert obj.comment is None
    assert obj.key == ("data", "192.0.2.0/24")
