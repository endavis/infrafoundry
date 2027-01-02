"""Re-address and link removal: conf edits, plan, live state and validator (#2187)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers.proxmox.corosync import conf
from infrafoundry.providers.proxmox.corosync.live import (
    parse_cfgtool_addresses,
    parse_running_version,
    read_live,
)
from infrafoundry.providers.proxmox.corosync.plan import LiveCluster, diff
from infrafoundry.providers.proxmox.corosync.spec import CorosyncSpec, spec_from_resource
from infrafoundry.providers.proxmox.validators import CorosyncConfigValidator
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext

pytestmark = pytest.mark.unit

NETS = {0: "192.0.2", 1: "198.51.100", 2: "203.0.113"}
ADDRESSES = {f"pve{i}": {k: f"{NETS[k]}.1{i}" for k in (0, 1)} for i in (1, 2, 3)}
BLOCK_0 = (
    "  interface {\n    # keep me\n    linknumber: 0\n    knet_link_priority: 5\n"
    "    mcastport: 5405\n  }\n"
)
BLOCK_1 = "  interface {\n    linknumber: 1\n  }\n"


def _text(blocks: str = BLOCK_0 + BLOCK_1, links: tuple[int, ...] = (0, 1)) -> str:
    nodelist = "".join(
        f"  node {{\n    name: pve{i}\n"
        + "".join(f"    ring{k}_addr: {NETS[k]}.1{i}\n" for k in links)
        + "  }\n"
        for i in (1, 2, 3)
    )
    return f"nodelist {{\n{nodelist}}}\ntotem {{\n  config_version: 4\n{blocks}}}\n"


@pytest.mark.parametrize("blocks", [BLOCK_0 + BLOCK_1, ""])
def test_remove_link_zero_with_and_without_blocks(blocks: str) -> None:
    out, block = conf.remove_link(_text(blocks), 0)
    root = conf.parse(out)
    assert conf.link_numbers(root) == {1}
    assert conf.node_addresses(root)["pve1"] == {1: "198.51.100.11"}
    assert conf.config_version(root) == 5
    assert (block is None) == (blocks == "")


def test_remove_link_two() -> None:
    three = conf.add_links(
        _text(), {2: None}, {f"pve{i}": {2: f"203.0.113.1{i}"} for i in (1, 2, 3)}
    )
    out, _ = conf.remove_link(three, 2)
    assert out == _text().replace("config_version: 4", "config_version: 6")


def test_remove_then_add_keeps_the_block() -> None:
    removed, block = conf.remove_link(_text(), 0)
    assert block is not None
    added = conf.add_links(removed, {0: 5, 1: None}, ADDRESSES, blocks={0: block})
    for line in ("# keep me", "knet_link_priority: 5", "mcastport: 5405"):
        assert line in added
    assert conf.config_version(conf.parse(added)) == 6
    assert conf.node_addresses(conf.parse(added)) == ADDRESSES


@pytest.mark.parametrize(
    ("text", "link", "message"),
    [
        (_text("", (0,)), 0, "only link"),
        (_text(), 2, "not in corosync.conf"),
        (_text(BLOCK_0.replace("mcastport", "bindnetaddr") + BLOCK_1), 0, "bindnetaddr"),
        (_text(BLOCK_0.replace("mcastport", "ringnumber") + BLOCK_1), 0, "ringnumber"),
    ],
)
def test_remove_link_refusals(text: str, link: int, message: str) -> None:
    with pytest.raises(conf.CorosyncChangeRefused, match=message):
        conf.remove_link(text, link)


def test_adding_a_link_to_a_file_without_blocks_is_idempotent() -> None:
    once = conf.add_links(_text("", (0,)), {0: None, 1: None}, ADDRESSES)
    assert conf.link_numbers(conf.parse(once)) == {0, 1}
    assert conf.add_links(once, {0: None, 1: None}, ADDRESSES) == once


def _config(link0: str = "192.0.2", **overrides: Any) -> dict[str, Any]:
    config: dict[str, Any] = {
        "links": [{"link": 0, "allow_readdress": True}, {"link": 1}],
        "nodes": {
            f"pve{i}": {"ring0_addr": f"{link0}.1{i}", "ring1_addr": f"198.51.100.1{i}"}
            for i in (1, 2, 3)
        },
    }
    config.update(overrides)
    return config


def _resource(config: dict[str, Any]) -> ResourceConfig:
    return ResourceConfig(name="cluster", type="corosync", provider="proxmox", config=config)


def _spec(link0: str = "203.0.113", **overrides: Any) -> CorosyncSpec:
    return spec_from_resource(_resource(_config(link0, **overrides)))


def _live(*links: int) -> LiveCluster:
    links = links or (0, 1)
    return LiveCluster(
        quorate=True,
        nodes={f"pve{i}": {k: f"{NETS[k]}.1{i}" for k in links} for i in (1, 2, 3)},
        links=dict.fromkeys(links),
        interfaces={f"pve{i}": {f"{net}.1{i}" for net in NETS.values()} for i in (1, 2, 3)},
        online={f"pve{i}": True for i in (1, 2, 3)},
    )


def test_readdress_with_the_opt_in() -> None:
    plan = diff(_spec(), _live())
    assert not plan.refusals and plan.has_changes
    assert plan.counts == {"create": 0, "update": 1, "delete": 0}
    line = plan.summary_lines()[0]
    assert line.startswith("re-address link 0") and "pve1 192.0.2.11 -> 203.0.113.11" in line


def test_removal_with_the_opt_in() -> None:
    plan = diff(_spec("192.0.2", remove_links=[2]), _live(0, 1, 2))
    assert not plan.refusals and plan.remove == [2]
    assert plan.counts == {"create": 0, "update": 0, "delete": 1}
    assert plan.summary_lines()[0].startswith("remove link 2: pve1=203.0.113.11")


def test_both_are_refused_without_the_opt_in() -> None:
    plan = diff(_spec(links=[{"link": 0}, {"link": 1}]), _live(0, 1, 2))
    assert any("refusing to change" in r and "allow_readdress" in r for r in plan.refusals)
    assert any("would remove link 2" in r and "remove_links" in r for r in plan.refusals)


def test_opt_ins_left_in_give_an_empty_plan() -> None:
    plan = diff(_spec("192.0.2", remove_links=[2]), _live())
    assert not plan.has_changes and not plan.refusals and not plan.guarded


def test_refuses_two_changed_links() -> None:
    plan = diff(_spec(remove_links=[2]), _live(0, 1, 2))
    assert any("one link per run" in r for r in plan.refusals)


def test_refuses_a_change_with_an_addition() -> None:
    spec = _spec(links=[{"link": 0, "allow_readdress": True}, {"link": 1}, {"link": 2}])
    for i, node in enumerate(spec.nodes.values(), start=1):
        node.addresses[2] = f"203.0.113.9{i}"
    assert any("run of its own" in r for r in diff(spec, _live()).refusals)


def test_refuses_the_only_link() -> None:
    spec = _spec(
        links=[{"link": 0, "allow_readdress": True}],
        nodes={f"pve{i}": {"ring0_addr": f"203.0.113.1{i}"} for i in (1, 2, 3)},
    )
    assert any("only link" in r for r in diff(spec, _live(0)).refusals)


def test_refuses_to_remove_link_zero() -> None:
    plan = diff(_spec("192.0.2", remove_links=[0]), _live())
    assert any("link 0 cannot be removed" in r and "ring0_addr" in r for r in plan.refusals)


@pytest.mark.parametrize(
    ("network", "message"),
    [("host-a.example.com", "not an IP address"), ("198.18.0", "not on any")],
)
def test_refuses_a_bad_new_address(network: str, message: str) -> None:
    assert any(message in r for r in diff(_spec(network), _live()).refusals)


def test_refuses_a_re_address_when_not_quorate() -> None:
    live = _live()
    live.quorate = False
    assert any("quorate" in r for r in diff(_spec(), live).refusals)


@pytest.mark.parametrize("online", [{"pve3": False}, {}])
def test_refuses_a_re_address_with_an_offline_or_unknown_node(online: dict[str, bool]) -> None:
    live = _live()
    live.online = {"pve1": True, "pve2": True, **online}
    assert any("'pve3' is offline" in r for r in diff(_spec(), live).refusals)


def test_refuses_an_addition_with_an_offline_node() -> None:
    live = _live(0)
    live.online["pve2"] = False
    assert any("offline" in r for r in diff(_spec("192.0.2"), live).refusals)


def test_offline_node_without_changes_is_not_refused() -> None:
    live = _live()
    live.online["pve2"] = False
    assert not diff(_spec("192.0.2"), live).refusals


def test_missing_link_with_the_opt_in_is_added_again() -> None:
    plan = diff(_spec(), _live(1))
    assert not plan.refusals and plan.re_add == [0]
    assert plan.summary_lines()[0].startswith("add link 0:")


def test_parse_running_state() -> None:
    text = "LINK ID 0 udp\n\taddr\t= 192.0.2.11\nLINK ID 1 udp\n\taddr\t= 198.51.100.11\n"
    assert parse_cfgtool_addresses(text) == {0: "192.0.2.11", 1: "198.51.100.11"}
    assert parse_running_version("totem.config_version (u64) = 21\n") == 21
    assert parse_running_version("Can't get key totem.config_version\n") is None


def test_read_live_unites_blocks_and_ring_addresses_and_reads_online() -> None:
    data: dict[str, object] = {
        "cluster/status": [
            {"type": "cluster", "quorate": 1},
            {"type": "node", "name": "pve1", "online": 1},
            {"type": "node", "name": "pve2", "online": 0},
        ],
        "cluster/config/nodes": [{"node": "pve1", "ring0_addr": "a", "ring1_addr": "b"}],
        "cluster/config/totem": {"interface": {"1": {"linknumber": "1"}}},
    }

    class Client:
        def get_json(self, endpoint: str) -> dict[str, object]:
            return {"data": data[endpoint]}

    live = read_live(Client(), [])  # type: ignore[arg-type]
    assert live.links == {0: None, 1: None}
    assert live.online == {"pve1": True, "pve2": False}


def _errors(config: dict[str, Any]) -> list[str]:
    report = ValidationReport()
    CorosyncConfigValidator(report).validate(ProxmoxConfigContext(corosync=[_resource(config)]))
    return [r.check_name for r in report.results if not r.passed]


def test_valid_opt_ins_pass() -> None:
    assert _errors(_config(remove_links=[2, 7])) == []


def test_allow_readdress_must_be_a_boolean() -> None:
    links = [{"link": 0, "allow_readdress": "yes"}, {"link": 1}]
    assert "proxmox_corosync_cluster_allow_readdress" in _errors(_config(links=links))


@pytest.mark.parametrize("value", [2, [True], ["2"], [8], [-1], [0], [1], [2, 2]])
def test_bad_remove_links(value: object) -> None:
    assert "proxmox_corosync_cluster_remove_links" in _errors(_config(remove_links=value))
