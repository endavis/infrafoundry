"""``HostKeyScope`` decides which packages the host-key overlay reads the vault for (#1984)."""

from __future__ import annotations

import pytest

from infrafoundry.cli.commands.infra._firewall import host_key_scope_for
from infrafoundry.core.config.host_key_scope import (
    HostKeyScope,
    active_host_key_scope,
    host_key_scope,
)

pytestmark = pytest.mark.unit


def test_covers_matches_by_provider_base() -> None:
    scope = HostKeyScope(providers=frozenset({"kubernetes"}))
    assert scope.covers("pkg", ["kubernetes@cluster1"], [])
    assert not scope.covers("pkg", ["proxmox"], [])


def test_instance_ids_normalise_to_the_base() -> None:
    assert HostKeyScope(providers=frozenset({"kubernetes@cluster1"})).providers == frozenset(
        {"kubernetes"}
    )


def test_package_and_resource_dimensions_cover_on_their_own() -> None:
    assert HostKeyScope(packages=frozenset({"example-app"})).covers("example-app", [], [])
    assert HostKeyScope(resources=frozenset({"vm-01"})).covers("pkg", [], ["vm-01"])
    assert not HostKeyScope(resources=frozenset({"vm-01"})).covers("pkg", ["proxmox"], ["vm-02"])


def test_an_empty_scope_covers_nothing() -> None:
    assert not HostKeyScope().covers("pkg", ["proxmox"], ["vm-01"])


def test_nested_scopes_restore_the_previous_one_even_after_an_error() -> None:
    outer = HostKeyScope(providers=frozenset({"proxmox"}))
    inner = HostKeyScope(providers=frozenset({"kubernetes"}))
    assert active_host_key_scope() is None
    with host_key_scope(outer):
        with pytest.raises(RuntimeError), host_key_scope(inner):
            assert active_host_key_scope() is inner
            raise RuntimeError("boom")
        assert active_host_key_scope() is outer
    assert active_host_key_scope() is None


def test_scope_for_without_filters_is_none() -> None:
    assert host_key_scope_for((), ()) is None


def test_scope_for_maps_instance_options_to_their_bases() -> None:
    scope = host_key_scope_for(("proxmox",), ("fw1",), ("cluster1",), ("ap1",))
    assert scope is not None
    assert scope.providers == frozenset({"proxmox", "opnsense", "kubernetes", "openwrt"})


def test_scope_for_maps_package_and_resources() -> None:
    scope = host_key_scope_for((), (), package="example-app", resources=("vm-01",))
    assert scope == HostKeyScope(
        packages=frozenset({"example-app"}), resources=frozenset({"vm-01"})
    )
