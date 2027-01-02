"""Editing a node's own line of the hosts file (#2188)."""

from __future__ import annotations

import ipaddress

import pytest
from hypothesis import given
from hypothesis import strategies as st

from infrafoundry.providers.proxmox.node_address.hosts import own_line, replace_address

pytestmark = pytest.mark.unit

FQDN = "pve1.example.com"


def _replace(text: str) -> str:
    return replace_address(text, "pve1", FQDN, "198.51.100.11")


@pytest.mark.parametrize(
    "text",
    [
        "# 192.0.2.11 pve1.example.com pve1 old\n192.0.2.12 pve1.example.com pve1 # was .5\n",
        "192.0.2.12\tpve1.example.com\tpve1 mail.example.com\n",
        "127.0.0.1 localhost\r\n192.0.2.12 pve1.example.com pve1\r\n",
        "  192.0.2.12   PVE1.Example.COM  Pve1\n::1 ip6-localhost\n",
        "192.0.2.12 pve1.example.com pve1",
    ],
)
def test_only_the_address_changes(text: str) -> None:
    changed = _replace(text)

    assert changed == text.replace("192.0.2.12", "198.51.100.11")
    assert own_line(changed, "pve1", FQDN).address == "198.51.100.11"


def test_a_commented_line_keeps_its_address() -> None:
    text = "# 192.0.2.11 pve1.example.com pve1\n192.0.2.11 pve1.example.com pve1\n"

    assert _replace(text) == (
        "# 192.0.2.11 pve1.example.com pve1\n198.51.100.11 pve1.example.com pve1\n"
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("127.0.0.1 localhost\n", "no line"),
        ("# 192.0.2.11 pve1.example.com pve1\n", "no line"),
        ("192.0.2.11 pve1.example.com pve1\n192.0.2.12 pve1\n", "several lines"),
        ("192.0.2.11 pve1.example.com pve1\nfd00::1 pve1.example.com\n", "several lines"),
        ("127.0.1.1 pve1.example.com pve1\n", "loopback"),
        ("2001:db8::1 pve1.example.com pve1\n", "no IPv4"),
        ("192.0.2.11 pve1\n", "lacks pve1.example.com"),
        ("192.0.2.11 pve1.example.com\n", "lacks pve1"),
    ],
)
def test_refusals(text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _replace(text)


_blank = st.text(alphabet=" \t", min_size=1, max_size=3)
_other = st.sampled_from(
    [
        "",
        "# 192.0.2.9 pve1.example.com pve1",
        "127.0.0.1 localhost",
        "::1\tip6-localhost  ip6-loopback # pve1",
        "192.0.2.20 nas.example.com nas\r",
    ]
)
_address = st.ip_addresses(v=4).filter(lambda a: not a.is_loopback)


@pytest.mark.property
@given(
    before=st.lists(_other, max_size=4),
    after=st.lists(_other, max_size=4),
    indent=st.text(alphabet=" \t", max_size=3),
    gap=_blank,
    tail=st.sampled_from(["", "\r", " # comment", "  alias.example.net"]),
    old=_address,
    new=_address,
)
def test_only_the_address_token_differs(
    before: list[str],
    after: list[str],
    indent: str,
    gap: str,
    tail: str,
    old: ipaddress.IPv4Address,
    new: ipaddress.IPv4Address,
) -> None:
    rest = f"{gap}pve1.example.com{gap}pve1{tail}"
    text = "\n".join([*before, f"{indent}{old}{rest}", *after])

    assert replace_address(text, "pve1", FQDN, str(new)) == "\n".join(
        [*before, f"{indent}{new}{rest}", *after]
    )
