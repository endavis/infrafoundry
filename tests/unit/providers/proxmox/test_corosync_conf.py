"""Unit tests for the pure corosync.conf functions (#1830)."""

from __future__ import annotations

import pytest

from infrafoundry.providers.proxmox.corosync import conf

pytestmark = pytest.mark.unit

SAMPLE = """\
logging {
  debug: off
  to_syslog: yes
}

nodelist {
  node {
    name: pve1
    nodeid: 1
    quorum_votes: 1
    ring0_addr: 192.0.2.11
  }
  node {
    name: pve2
    nodeid: 2
    quorum_votes: 1
    ring0_addr: 192.0.2.12
  }
  node {
    name: pve3
    nodeid: 3
    quorum_votes: 1
    ring0_addr: 192.0.2.13
  }
}

quorum {
  provider: corosync_votequorum
}

totem {
  cluster_name: lab
  config_version: 3
  interface {
    linknumber: 0
  }
  ip_version: ipv4-6
  version: 2
}
"""

EXPECTED = """\
logging {
  debug: off
  to_syslog: yes
}

nodelist {
  node {
    name: pve1
    nodeid: 1
    quorum_votes: 1
    ring0_addr: 192.0.2.11
    ring1_addr: 198.51.100.11
  }
  node {
    name: pve2
    nodeid: 2
    quorum_votes: 1
    ring0_addr: 192.0.2.12
    ring1_addr: 198.51.100.12
  }
  node {
    name: pve3
    nodeid: 3
    quorum_votes: 1
    ring0_addr: 192.0.2.13
    ring1_addr: 198.51.100.13
  }
}

quorum {
  provider: corosync_votequorum
}

totem {
  cluster_name: lab
  config_version: 4
  interface {
    linknumber: 0
  }
  interface {
    linknumber: 1
  }
  ip_version: ipv4-6
  version: 2
}
"""

LINK1 = {
    "pve1": {0: "192.0.2.11", 1: "198.51.100.11"},
    "pve2": {0: "192.0.2.12", 1: "198.51.100.12"},
    "pve3": {0: "192.0.2.13", 1: "198.51.100.13"},
}


def test_round_trip_is_byte_identical() -> None:
    assert conf.serialize(conf.parse(SAMPLE)) == SAMPLE


def test_comments_unknown_keys_and_nested_sections_survive() -> None:
    text = "# header\nextra {\n  # note\n  odd: value with spaces\n  inner {\n    a: b\n  }\n}\n"
    assert conf.serialize(conf.parse(text)) == text


@pytest.mark.parametrize(
    "text", ["totem {\n  a: b\n}\n}\n", "totem {\n  a: b\n", "totem {\n  oops\n}\n"]
)
def test_malformed_input_raises(text: str) -> None:
    with pytest.raises(conf.CorosyncConfError):
        conf.parse(text)


def test_reads_version_links_and_addresses() -> None:
    root = conf.parse(SAMPLE)
    assert conf.config_version(root) == 3
    assert conf.link_numbers(root) == {0}
    assert conf.node_addresses(root)["pve2"] == {0: "192.0.2.12"}


def test_add_link_one() -> None:
    assert conf.add_links(SAMPLE, {0: None, 1: None}, LINK1) == EXPECTED


def test_priority_written_only_when_set() -> None:
    with_priority = conf.add_links(SAMPLE, {0: None, 1: 10}, LINK1)
    assert "    linknumber: 1\n    knet_link_priority: 10\n  }" in with_priority
    assert "knet_link_priority" not in EXPECTED


def test_implicit_link_zero_appends_interface_in_totem() -> None:
    text = SAMPLE.replace("  interface {\n    linknumber: 0\n  }\n", "")
    assert conf.link_numbers(conf.parse(text)) == {0}
    out = conf.add_links(text, {0: None, 1: None}, LINK1)
    assert "  version: 2\n  interface {\n    linknumber: 1\n  }\n}" in out
    assert "config_version: 4" in out


def test_idempotent_after_apply() -> None:
    once = conf.add_links(SAMPLE, {0: None, 1: None}, LINK1)
    assert conf.add_links(once, {0: None, 1: None}, LINK1) == once


def test_two_links_bump_version_once() -> None:
    addresses = {n: {**a, 2: a[1].replace("198.51.100", "203.0.113")} for n, a in LINK1.items()}
    out = conf.add_links(SAMPLE, {0: None, 1: None, 2: None}, addresses)
    root = conf.parse(out)
    assert conf.config_version(root) == 4
    assert conf.link_numbers(root) == {0, 1, 2}
    assert conf.node_addresses(root)["pve1"][2] == "203.0.113.11"


def test_re_address_and_unknown_node_are_refused() -> None:
    changed = {**LINK1, "pve1": {0: "192.0.2.99", 1: "198.51.100.11"}}
    with pytest.raises(conf.CorosyncChangeRefused):
        conf.add_links(SAMPLE, {0: None, 1: None}, changed)
    with pytest.raises(conf.CorosyncChangeRefused):
        conf.add_links(SAMPLE, {0: None}, {"pve9": {0: "192.0.2.19"}})
