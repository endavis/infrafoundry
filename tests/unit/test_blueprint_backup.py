"""The ``backup`` input of the blueprints that create Proxmox guests (#2103).

Every blueprint renders one line, ``backup: {{ backup | tojson }}``, on each of its guests, so a
boolean, ``null`` or a mapping passes through intact. Only ``ontap-cluster`` defaults to
``false``; the others default to ``null``, which edits no hand-made job.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.package_loader import PackageLoader

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_ENVS = REPO_ROOT / "example-config" / "envs"
BLOCK: dict[str, Any] = {
    "storage": "backup-store",
    "schedule": "sat 02:30",
    "mode": "stop",
    "retention": {"keep_last": 3, "keep_weekly": 4},
}

# blueprint -> (provider block or "", number of guests its template renders with the placeholders)
BLUEPRINTS = {
    "ontap-cluster": ("", 2),
    "service-vm": ("", 1),
    "aiqum": ("", 1),
    "routeros-chr": ("", 1),
    "opnsense-vm": ("", 1),
    "openwrt-vm": ("", 1),
    "reverse-proxy": ("", 1),
    "console-connector": ("", 1),
    "k3s-cluster": ("proxmox", 2),
}
DEFAULTS: dict[str, Any] = dict.fromkeys(BLUEPRINTS) | {"ontap-cluster": False}

_PLACEHOLDERS: dict[str, Any] = {"integer": 100, "boolean": True, "list": []}


def _inputs(name: str, provider: str) -> list[dict[str, Any]]:
    raw = yaml.safe_load((REPO_ROOT / "blueprints" / name / "blueprint.yaml").read_text())
    block = raw["providers"][provider] if provider else raw
    return (
        [*(raw.get("inputs") or []), *(block.get("inputs") or [])] if provider else block["inputs"]
    )


def _context(name: str, provider: str, **overrides: Any) -> dict[str, Any]:
    context: dict[str, Any] = {}
    for entry in _inputs(name, provider):
        if "default" in entry:
            context[entry["name"]] = entry["default"]
        else:
            context[entry["name"]] = _PLACEHOLDERS.get(entry.get("type", ""), "placeholder")
    if name == "k3s-cluster":
        context["agents"] = [
            {
                "name": "agent-1",
                "vmid": 211,
                "target_node": "pve1",
                "mac": "02:00:00:00:00:01",
                "ip": "192.0.2.21",
            }
        ]
    return {**context, **overrides}


def _guests(name: str, provider: str, **overrides: Any) -> list[dict[str, Any]]:
    resolver = BlueprintResolver(EXAMPLE_ENVS)
    blueprint = resolver.resolve(name)
    block = blueprint["providers"][provider] if provider else blueprint
    blueprint_dir = Path(blueprint["blueprint_dir"])
    loader = PackageLoader(EXAMPLE_ENVS)
    guests: list[dict[str, Any]] = []
    for resource in block["resources"]:
        rendered = loader._render_resource_file(
            blueprint_dir / resource,
            _context(name, provider, **overrides),
            provider=provider or None,
        )
        guests.extend(g for g in rendered.get("vms", []) if isinstance(g, dict))
    return guests


@pytest.mark.parametrize("name", sorted(BLUEPRINTS))
def test_input_is_declared_with_the_expected_default(name: str) -> None:
    provider, _count = BLUEPRINTS[name]
    entries = [e for e in _inputs(name, provider) if e["name"] == "backup"]

    assert len(entries) == 1
    assert "default" in entries[0]
    assert entries[0]["default"] is DEFAULTS[name]
    assert "type" not in entries[0]  # a boolean, null or mapping


@pytest.mark.parametrize("name", sorted(BLUEPRINTS))
def test_default_is_rendered_on_every_guest(name: str) -> None:
    provider, count = BLUEPRINTS[name]

    guests = _guests(name, provider)

    assert len(guests) == count
    assert all("backup" in g and g["backup"] is DEFAULTS[name] for g in guests)


@pytest.mark.parametrize("name", sorted(BLUEPRINTS))
@pytest.mark.parametrize("value", [None, False, BLOCK], ids=["null", "false", "mapping"])
def test_any_value_passes_through_intact(name: str, value: Any) -> None:
    provider, count = BLUEPRINTS[name]

    guests = _guests(name, provider, backup=value)

    assert [g["backup"] for g in guests] == [value] * count


def test_ontap_cluster_defaults_both_nodes_to_false() -> None:
    assert [g["backup"] for g in _guests("ontap-cluster", "")] == [False, False]


@pytest.mark.parametrize("name", sorted(set(BLUEPRINTS) - {"ontap-cluster"}))
def test_the_other_blueprints_default_to_null(name: str) -> None:
    provider, _count = BLUEPRINTS[name]

    assert all(g["backup"] is None for g in _guests(name, provider))
