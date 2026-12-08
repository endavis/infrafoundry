"""Unit tests for the corosync spec, diff and cfgtool parser (#1830)."""

from __future__ import annotations

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.proxmox.corosync.live import parse_cfgtool_status
from infrafoundry.providers.proxmox.corosync.plan import LiveCluster, diff
from infrafoundry.providers.proxmox.corosync.spec import CorosyncSpec, spec_from_resource

pytestmark = pytest.mark.unit


def _resource(**overrides: object) -> ResourceConfig:
    config: dict[str, object] = {
        "links": [{"link": 0}, {"link": 1, "knet_link_priority": 10}],
        "nodes": {
            f"pve{i}": {"ring0_addr": f"192.0.2.1{i}", "ring1_addr": f"198.51.100.1{i}"}
            for i in (1, 2, 3)
        },
    }
    config.update(overrides)
    return ResourceConfig(name="cluster", type="corosync", provider="proxmox", config=config)


def _spec() -> CorosyncSpec:
    return spec_from_resource(_resource())


def _live(*, with_link1: bool = False, **overrides: object) -> LiveCluster:
    nodes = {f"pve{i}": {0: f"192.0.2.1{i}"} for i in (1, 2, 3)}
    if with_link1:
        for i in (1, 2, 3):
            nodes[f"pve{i}"][1] = f"198.51.100.1{i}"
    live = LiveCluster(
        quorate=True,
        nodes=nodes,
        links={0: None, 1: 10} if with_link1 else {0: None},
        interfaces={f"pve{i}": {f"192.0.2.1{i}", f"198.51.100.1{i}"} for i in (1, 2, 3)},
    )
    for key, value in overrides.items():
        setattr(live, key, value)
    return live


def test_spec_parses_links_addresses_and_default_edit_node() -> None:
    spec = _spec()
    assert spec.link_map == {0: None, 1: 10}
    assert spec.nodes["pve2"].addresses == {0: "192.0.2.12", 1: "198.51.100.12"}
    assert spec.edit_node == "pve1"
    assert spec.nodes["pve1"].host == "pve1"


def test_diff_adds_link_one() -> None:
    plan = diff(_spec(), _live())
    assert plan.has_changes and not plan.refusals
    assert plan.counts["create"] == 1
    line = plan.summary_lines()[0]
    assert line.startswith("add link 1:") and "pve1=198.51.100.11" in line


def test_diff_after_apply_has_no_changes() -> None:
    plan = diff(_spec(), _live(with_link1=True))
    assert not plan.has_changes and not plan.refusals


def test_refuses_when_not_quorate() -> None:
    assert any("quorate" in r for r in diff(_spec(), _live(quorate=False)).refusals)


def test_refuses_to_remove_a_live_link() -> None:
    live = _live(links={0: None, 1: None, 2: None})
    assert any("would remove link 2" in r for r in diff(_spec(), live).refusals)


def test_refuses_to_re_address() -> None:
    live = _live()
    live.nodes["pve1"][0] = "192.0.2.77"
    assert any("refusing to change" in r for r in diff(_spec(), live).refusals)


def test_refuses_to_change_priority() -> None:
    live = _live(with_link1=True, links={0: None, 1: 20})
    assert any("knet_link_priority" in r for r in diff(_spec(), live).refusals)


def test_refuses_node_set_mismatch() -> None:
    live = _live()
    live.nodes["pve4"] = {0: "192.0.2.14"}
    assert any("not declared" in r for r in diff(_spec(), live).refusals)
    spec = spec_from_resource(
        _resource(
            nodes={**_resource().config["nodes"], "pve5": {"ring0_addr": "a", "ring1_addr": "b"}}
        )
    )
    assert any("not in the cluster" in r for r in diff(spec, _live()).refusals)


def test_refuses_address_not_on_an_interface() -> None:
    live = _live()
    live.interfaces["pve3"] = {"192.0.2.13"}
    assert any("not on any" in r for r in diff(_spec(), live).refusals)


CFGTOOL = """Local node ID 1, transport knet
LINK ID 0 udp
\taddr\t= 192.0.2.11
\tstatus:
\t\tnodeid:          1:\tlocalhost
\t\tnodeid:          2:\tconnected
LINK ID 1 udp
\taddr\t= 198.51.100.11
\tstatus:
\t\tnodeid:          1:\tlocalhost
\t\tnodeid:          2:\tdisconnected
"""


def test_parse_cfgtool_status() -> None:
    assert parse_cfgtool_status(CFGTOOL) == {
        0: {1: "localhost", 2: "connected"},
        1: {1: "localhost", 2: "disconnected"},
    }


def test_parse_cfgtool_unexpected_text_is_empty() -> None:
    assert parse_cfgtool_status("something else entirely\n") == {}
