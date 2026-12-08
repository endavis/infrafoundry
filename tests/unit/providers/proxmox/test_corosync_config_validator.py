"""Unit tests for CorosyncConfigValidator and its generate_terraform wiring (#1830)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.exceptions import SchemaValidationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.validators import CorosyncConfigValidator
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext

pytestmark = pytest.mark.unit


def _config(**overrides: Any) -> dict[str, Any]:
    config: dict[str, Any] = {
        "links": [{"link": 0}, {"link": 1}],
        "nodes": {
            f"pve{i}": {"ring0_addr": f"192.0.2.1{i}", "ring1_addr": f"198.51.100.1{i}"}
            for i in (1, 2, 3)
        },
    }
    config.update(overrides)
    return config


def _resource(name: str = "cluster", **overrides: Any) -> ResourceConfig:
    return ResourceConfig(
        name=name, type="corosync", provider="proxmox", config=_config(**overrides)
    )


def _errors(*resources: ResourceConfig) -> list[str]:
    report = ValidationReport()
    CorosyncConfigValidator(report).validate(ProxmoxConfigContext(corosync=list(resources)))
    return [r.check_name for r in report.results if not r.passed]


def test_valid_config_passes() -> None:
    assert _errors(_resource(edit_node="pve2")) == []


def test_link_out_of_range_and_duplicate() -> None:
    assert "proxmox_corosync_cluster_link" in _errors(_resource(links=[{"link": 0}, {"link": 8}]))
    assert "proxmox_corosync_cluster_link_duplicate" in _errors(
        _resource(links=[{"link": 0}, {"link": 0}])
    )


def test_missing_and_undeclared_ring_addresses() -> None:
    nodes = _config()["nodes"]
    del nodes["pve2"]["ring1_addr"]
    assert "proxmox_corosync_cluster_node_pve2_ring1_addr" in _errors(_resource(nodes=nodes))
    nodes = _config()["nodes"]
    nodes["pve1"]["ring2_addr"] = "203.0.113.11"
    assert "proxmox_corosync_cluster_node_pve1_ring2_undeclared" in _errors(_resource(nodes=nodes))


def test_bad_and_duplicate_addresses() -> None:
    nodes = _config()["nodes"]
    nodes["pve1"]["ring1_addr"] = "not an address!"
    assert "proxmox_corosync_cluster_node_pve1_ring1_addr" in _errors(_resource(nodes=nodes))
    nodes = _config()["nodes"]
    nodes["pve2"]["ring1_addr"] = nodes["pve1"]["ring1_addr"]
    assert "proxmox_corosync_cluster_ring1_duplicate" in _errors(_resource(nodes=nodes))


def test_unknown_edit_node_and_two_resources() -> None:
    assert "proxmox_corosync_cluster_edit_node" in _errors(_resource(edit_node="pve9"))
    assert "proxmox_corosync_count" in _errors(_resource("a"), _resource("b"))


def test_generate_terraform_rejects_invalid_corosync(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    output_dir = tmp_path / "output"
    config_dir.mkdir()
    output_dir.mkdir()
    provider = ProxmoxProvider(config_dir, output_dir)
    provider.set_environment("test")
    with pytest.raises(SchemaValidationError, match="corosync"):
        provider.generate_terraform([_resource(links=[{"link": 9}])])
