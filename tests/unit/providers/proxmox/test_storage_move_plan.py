"""Which storages a run replaces or removes (#2189)."""

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.stored_config import PACKAGE_SECRET_MARKER
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.storage_move.plan import (
    StorageMove,
    StorageMovePlan,
    detect_changes,
    needs_live,
    source_of,
    unverified,
)

pytestmark = pytest.mark.unit

LIVE = {"data-share": {"type": "nfs", "server": "192.0.2.10", "export": "/export/data"}}


def _storage(name: str = "data-share", import_id: str | None = None, **config: Any) -> Any:
    base = {"name": name, "backend": "nfs", "server": "192.0.2.10", "export": "/export/data"}
    return ResourceConfig(
        name=name,
        type="storage",
        provider="proxmox",
        config={**base, **config},
        import_id=import_id,
    )


def _managed(**config: Any) -> dict[str, list[ResourceConfig]]:
    return {"storage": [_storage(**config)]}


def test_no_managed_storage_and_no_import_id_needs_no_read() -> None:
    assert not needs_live([_storage()], None, None)
    assert not needs_live([_storage(backend="dir")], None, _managed(backend="dir"))
    assert needs_live([_storage()], None, _managed())
    assert needs_live([_storage(import_id="data-share")], None, None)


def test_the_provider_makes_no_api_call_without_need(tmp_path: Path) -> None:
    provider = ProxmoxProvider(tmp_path, tmp_path / "out")
    with patch.object(ProxmoxProvider, "_storage_move_manager", side_effect=AssertionError):
        assert not provider.storage_move_plan("test", [_storage()]).has_changes
        assert provider.storage_move_apply("test", [_storage()]).success
        assert provider.storage_move_verify("test", [_storage()]).success
        assert provider.storage_move_check_destroy("test", [_storage(backend="dir")]).success
        assert provider.storage_move_unmount_destroyed("test", []).success


@pytest.mark.parametrize(
    ("field", "value"),
    [("server", "198.51.100.10"), ("export", "/export/other"), ("preallocation", "metadata")],
)
def test_each_nfs_replacement_field_is_a_change(field: str, value: str) -> None:
    changes, refusals = detect_changes([_storage(**{field: value})], None, _managed(), LIVE)
    assert [c.name for c in changes] == ["data-share"]
    assert not refusals


@pytest.mark.parametrize("field", ["server", "share", "username", "domain"])
def test_each_cifs_replacement_field_is_a_change(field: str) -> None:
    config = {"backend": "cifs", "server": "192.0.2.10", "share": "data", "username": "u"}
    live = {"data-share": {"type": "cifs", **config}}
    resources = [_storage(**{**config, field: "other"})]
    changes, _ = detect_changes(resources, None, _managed(**config), live)
    assert len(changes) == 1


def test_other_fields_and_add_only_material_are_no_change() -> None:
    resources = [_storage(content_types=["iso"], nodes=["pve1"], options="vers=4")]
    assert detect_changes(resources, None, _managed(), LIVE) == ([], [])


def test_a_removal_is_found_in_a_full_run_only() -> None:
    changes, _ = detect_changes([], None, _managed(), LIVE)
    assert [(c.name, c.wanted) for c in changes] == [("data-share", None)]
    assert detect_changes([], ["other"], _managed(), LIVE) == ([], [])
    assert not needs_live([], ["other"], _managed())


def test_a_resource_filter_considers_only_the_named_storages() -> None:
    resources = [_storage(server="198.51.100.10")]
    assert detect_changes(resources, ["other"], _managed(), LIVE) == ([], [])
    assert len(detect_changes(resources, ["data-share"], _managed(), LIVE)[0]) == 1


def test_an_unmanaged_import_with_another_server_is_refused() -> None:
    resources = [_storage(import_id="data-share", server="198.51.100.10")]
    changes, refusals = detect_changes(resources, None, None, LIVE)
    assert not changes
    assert "import it with its current values" in refusals[0]
    assert detect_changes([_storage(import_id="data-share")], None, None, LIVE) == ([], [])


def test_a_changed_backend_is_refused() -> None:
    resources = [_storage(backend="cifs", share="data")]
    changes, refusals = detect_changes(resources, None, _managed(), LIVE)
    assert not changes
    assert "backend" in refusals[0]


def test_sources() -> None:
    assert source_of("nfs", {"server": "2001:db8::1", "export": "/e"}) == "[2001:db8::1]:/e"
    assert source_of("cifs", {"server": "192.0.2.10", "share": "s"}) == "//192.0.2.10/s"
    assert source_of("cifs", {"server": "h", "share": "s", "subdir": "/a"}) == "//h/s/a"


def test_unverified_ignores_values_hidden_in_the_row() -> None:
    moved = [_storage(server="198.51.100.10")]
    assert [r.name for r in unverified(moved, None, _managed())] == ["data-share"]
    hidden = _managed(export=PACKAGE_SECRET_MARKER)
    assert unverified([_storage()], None, hidden) == []


def test_summary_names_both_sources_the_nodes_and_the_files() -> None:
    move = StorageMove(
        "data-share",
        "nfs",
        "192.0.2.10:/e",
        "198.51.100.10:/e",
        ("pve1", "pve2"),
        "/p",
        False,
    )
    gone = StorageMove("old", "nfs", "192.0.2.10:/o", None, ("pve1",), "/o", False)
    moved, removed = StorageMovePlan(moves=[move, gone]).summary_lines()
    assert moved == (
        "move data-share: 192.0.2.10:/e -> 198.51.100.10:/e on pve1, pve2; the storage is "
        "removed and added again, files on the server are not touched"
    )
    assert removed.startswith("remove old: 192.0.2.10:/o on pve1;")
    assert StorageMovePlan(moves=[move, gone]).counts == {"update": 1, "delete": 1}


def test_an_import_id_without_a_live_entry_is_refused() -> None:
    resources = [_storage(import_id="data-share")]
    changes, refusals = detect_changes(resources, None, _managed(), {})
    assert not changes
    assert refusals == [
        "storage 'data-share' has import_id but does not exist in the cluster: "
        "remove import_id and apply to create it"
    ]
    assert detect_changes(resources, ["other"], None, {}) == ([], [])
    assert detect_changes([_storage()], None, _managed(), {}) == ([], [])
