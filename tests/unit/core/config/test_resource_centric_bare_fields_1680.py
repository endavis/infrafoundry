"""Bare fields on a resources-dir entry reach its config (#1680)."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrafoundry.core.config.resource_centric_loader import ResourceCentricLoader
from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.provider import ResourceConfig


def _load(tmp_path: Path, body: str) -> dict[str, ResourceConfig]:
    path = tmp_path / "dev" / "resources"
    path.mkdir(parents=True)
    (path / "r.yaml").write_text(body)
    return {r.name: r for r in ResourceCentricLoader(tmp_path).load_resources("dev")}


@pytest.mark.unit
class TestBareFields:
    """Entries without ``config:`` take their non-reserved keys as config."""

    def test_bare_entry_loads_its_fields(self, tmp_path: Path) -> None:
        loaded = _load(
            tmp_path,
            "resources:\n  - name: bare\n    provider: qnap\n    type: vlan\n"
            "    id: 10\n    tagged: [1]\n",
        )
        assert loaded["bare"].config == {"id": 10, "tagged": [1], "name": "bare"}

    def test_config_entry_unchanged(self, tmp_path: Path) -> None:
        loaded = _load(
            tmp_path,
            "resources:\n  - name: nested\n    provider: qnap\n    type: vlan\n"
            "    config:\n      id: 20\n",
        )
        assert loaded["nested"].config == {"id": 20, "name": "nested"}

    def test_mixed_entry_rejected_naming_keys(self, tmp_path: Path) -> None:
        body = (
            "resources:\n  - name: mixed\n    provider: qnap\n    type: vlan\n"
            "    tagged: [1]\n    id: 5\n    config:\n      id: 20\n"
        )
        with pytest.raises(InvalidConfigurationError) as exc:
            _load(tmp_path, body)
        assert "['id', 'tagged']" in str(exc.value)
        assert "mixed" in str(exc.value)
        assert "r.yaml" in str(exc.value)

    def test_reserved_keys_stay_out_of_config(self, tmp_path: Path) -> None:
        loaded = _load(
            tmp_path,
            "resources:\n  - name: res\n    provider: qnap\n    type: vlan\n"
            "    import_id: abc\n    id: 3\n",
        )
        assert loaded["res"].import_id == "abc"
        assert loaded["res"].config == {"id": 3, "name": "res"}

    def test_instance_selector_stays_out_of_config(self, tmp_path: Path) -> None:
        loaded = _load(
            tmp_path,
            "resources:\n  - name: rule\n    provider: opnsense\n    type: firewall_rule\n"
            "    firewall: fw-test\n    action: pass\n",
        )
        assert loaded["rule"].provider == "opnsense@fw-test"
        assert loaded["rule"].config == {"action": "pass", "name": "rule"}
