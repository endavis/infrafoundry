"""The shipped blueprints mark their first-boot address inputs (#1928)."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.blueprint_validator import BlueprintValidator

BLUEPRINTS_DIR = Path(__file__).resolve().parents[2] / "blueprints"

EXPECTED: dict[str, dict[str, str | None]] = {
    "routeros-chr": {"mgmt_ip": "mikrotik"},
    "openwrt-vm": {"mgmt_ip": None},
    "opnsense-vm": {"wan_ip": "opnsense", "lan_ip": "opnsense", "sync_ip": "opnsense"},
    "ontap-cluster": {
        "cluster_mgmt_ip": "ontap",
        "node01_mgmt_ip": "ontap",
        "node02_mgmt_ip": "ontap",
        "data_lif1_ip": "ontap",
        "data_lif2_ip": "ontap",
    },
}

UNMARKED = ["aiqum", "service-vm", "console-connector", "reverse-proxy", "k3s-cluster"]


@pytest.mark.unit
@pytest.mark.parametrize("blueprint", sorted(EXPECTED))
def test_blueprint_marks_its_address_inputs(blueprint: str) -> None:
    resolver = BlueprintResolver(BLUEPRINTS_DIR.parent)
    resolver.blueprints_dir = BLUEPRINTS_DIR
    manifest = resolver.resolve(blueprint)
    assert manifest["guest_address_inputs"] == EXPECTED[blueprint]
    assert not BlueprintValidator(manifest).validate().has_errors


@pytest.mark.unit
@pytest.mark.parametrize("blueprint", UNMARKED)
def test_other_blueprints_stay_unmarked(blueprint: str) -> None:
    resolver = BlueprintResolver(BLUEPRINTS_DIR.parent)
    resolver.blueprints_dir = BLUEPRINTS_DIR
    manifest = resolver.resolve(blueprint)
    assert manifest["guest_address_inputs"] == {}
    for block in (manifest["providers"] or {}).values():
        assert block["guest_address_inputs"] == {}
