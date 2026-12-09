"""Per-provider remote state locations (#1464)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from infrafoundry.core.backend_keys import (
    _derived_value,
    _location_field,
    _placeholder_hint,
    assign_backend_peers,
    backend_provider_ids,
    bare_location_warning,
    holds_bare_remote_state,
    holds_derived_remote_state,
    left_behind_warning,
    migration_warning,
    read_recorded_backend,
    resolve_backend_location,
)
from infrafoundry.core.config.backend_config import BackendConfig, BackendType
from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.providers.host import HostProvider

A = "opnsense"
B = "opnsense@fw-b"
BOTH = frozenset({A, B})


def _backend(kind: str, **overrides: Any) -> BackendConfig:
    configs: dict[str, dict[str, Any]] = {
        "s3": {"bucket": "example-tfstate", "key": "infra/dev/terraform.tfstate", "region": "r"},
        "azurerm": {
            "resource_group_name": "rg",
            "storage_account_name": "sa",
            "container_name": "c",
            "key": "dev/terraform.tfstate",
        },
        "gcs": {"bucket": "example-tfstate", "prefix": "infra/dev/"},
        "postgres": {"conn_str": "postgres://example.com/db", "schema_name": "tf"},
        "remote": {"organization": "example-org", "workspaces": {"name": "dev"}},
    }
    pin = overrides.pop("bare_key_provider", None)
    configs[kind].update(overrides)
    return BackendConfig(type=kind, bare_key_provider=pin, **{kind: configs[kind]})  # type: ignore[arg-type]


def _new(backend: BackendConfig, pid: str, peers: frozenset[str]) -> str | None:
    return resolve_backend_location(backend, pid, peers).new


@pytest.mark.parametrize("kind", ["s3", "azurerm", "gcs", "postgres", "remote"])
def test_single_provider_is_unchanged(kind: str) -> None:
    backend = _backend(kind)
    location = resolve_backend_location(backend, A, frozenset({A}))
    assert location.config == backend.get_backend_config()
    assert not location.auto_moved


@pytest.mark.parametrize("kind", ["s3", "azurerm", "gcs", "postgres", "remote"])
def test_multi_provider_locations_are_distinct_and_not_bare(kind: str) -> None:
    backend = _backend(kind)
    a, b = _new(backend, A, BOTH), _new(backend, B, BOTH)
    bare = resolve_backend_location(backend, A, frozenset({A})).new
    assert a != b
    assert bare not in {a, b}


def test_s3_inserts_segment_before_last() -> None:
    assert _new(_backend("s3"), B, BOTH) == "infra/dev/opnsense@fw-b/terraform.tfstate"


def test_s3_key_without_slash() -> None:
    assert _new(_backend("s3", key="terraform.tfstate"), B, BOTH) == (
        "opnsense@fw-b/terraform.tfstate"
    )


def test_gcs_trailing_slash_stripped() -> None:
    assert _new(_backend("gcs"), B, BOTH) == "infra/dev/opnsense@fw-b"


def test_remote_and_postgres_sanitize_at_sign() -> None:
    assert _new(_backend("remote"), B, BOTH) == "dev-opnsense-fw-b"
    assert _new(_backend("postgres"), B, BOTH) == "tf_opnsense_fw_b"


def test_remote_prefix() -> None:
    backend = BackendConfig(
        type=BackendType.TERRAFORM_CLOUD,
        remote={"organization": "o", "workspaces": {"prefix": "infra-"}},  # type: ignore[arg-type]
    )
    assert _new(backend, B, BOTH) == "infra-opnsense-fw-b-"


def test_pin_keeps_bare_key_and_only_others_move() -> None:
    backend = _backend("s3", bare_key_provider=A)
    assert _new(backend, A, BOTH) == "infra/dev/terraform.tfstate"
    assert resolve_backend_location(backend, B, BOTH).auto_moved
    assert not resolve_backend_location(backend, A, BOTH).auto_moved


def test_placeholder_overrides_pin_without_move() -> None:
    backend = _backend("s3", key="infra/{provider}/t.tfstate", bare_key_provider=A)
    location = resolve_backend_location(backend, A, BOTH)
    assert location.new == "infra/opnsense/t.tfstate"
    assert not location.auto_moved


def test_placeholder_works_for_single_provider() -> None:
    backend = _backend("s3", key="{provider}.tfstate")
    assert _new(backend, A, frozenset({A})) == "opnsense.tfstate"


def test_placeholder_remote_uses_slug() -> None:
    backend = _backend("remote", workspaces={"name": "dev-{provider}"})
    assert _new(backend, B, BOTH) == "dev-opnsense-fw-b"


def test_local_backend_renders_nothing_and_pin_is_not_validated() -> None:
    provider = Mock(renders_terraform_backend=True)
    backend = BackendConfig(bare_key_provider="nope")
    assert assign_backend_peers({A: provider}, [A], backend) == []


def test_invalid_pin_is_rejected() -> None:
    providers = {A: Mock(renders_terraform_backend=True)}
    with pytest.raises(InvalidConfigurationError, match="bare_key_provider"):
        assign_backend_peers(providers, [A], _backend("s3", bare_key_provider="nope"))


def test_host_provider_and_plain_mocks_are_not_peers(tmp_path: Any) -> None:
    providers = {
        A: Mock(renders_terraform_backend=True),
        "host": HostProvider(tmp_path, tmp_path),
        "other": Mock(),
    }
    assert backend_provider_ids(providers, ["host", A, "other", "missing"]) == {A}


def test_assignment_is_order_independent_and_sorted() -> None:
    def run(order: list[str]) -> list[str]:
        providers = {pid: Mock(renders_terraform_backend=True) for pid in order}
        moved = assign_backend_peers(providers, order, _backend("s3"))
        assert all(p.backend_peer_ids == BOTH for p in providers.values())
        return [m.provider_id for m in moved]

    assert run([A, B]) == run([B, A]) == sorted([A, B])


def test_warning_names_provider_keys_and_fixes() -> None:
    location = resolve_backend_location(_backend("s3"), B, BOTH)
    text = migration_warning(location, env_name="dev")
    parts = (
        B,
        location.old or "",
        location.new or "",
        f"backend.bare_key_provider: {B}",
        "{provider}",
        "terraform init -migrate-state",
        f"generated/dev/terraform/{B}/",
    )
    for part in parts:
        assert part in text
    assert "state backend migrate" not in text


def _write_recorded(tmp_path: Path, content: str) -> Path:
    (tmp_path / ".terraform").mkdir()
    (tmp_path / ".terraform" / "terraform.tfstate").write_text(content, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("content", [None, "{not json", "[1, 2]", "{}", '{"backend": "s3"}'])
def test_read_recorded_backend_returns_none(tmp_path: Path, content: str | None) -> None:
    if content is not None:
        _write_recorded(tmp_path, content)
    assert read_recorded_backend(tmp_path) is None


def test_read_recorded_backend_returns_the_backend(tmp_path: Path) -> None:
    backend = {"type": "s3", "config": {"key": "k"}}
    _write_recorded(tmp_path, json.dumps({"version": 3, "backend": backend}))
    assert read_recorded_backend(tmp_path) == backend


def _held(kind: str, recorded: dict[str, Any] | None, provider: str = B) -> bool:
    backend = _backend(kind)
    location = resolve_backend_location(backend, provider, BOTH)
    return holds_bare_remote_state(location, backend.type, recorded)


def test_holds_bare_remote_state_cases() -> None:
    bare = {"type": "s3", "config": {"key": "infra/dev/terraform.tfstate"}}
    assert _held("s3", bare)
    assert not _held("s3", None)
    assert not _held("s3", {"type": "local", "config": {"path": "x"}})
    assert not _held("s3", {"type": "gcs", "config": {"key": "infra/dev/terraform.tfstate"}})
    assert not _held("s3", {"type": "s3", "config": {"key": f"infra/dev/{B}/terraform.tfstate"}})
    assert not _held("s3", {"type": "s3"})
    assert not _held("s3", {"type": "s3", "config": "oops"})


def test_holds_bare_remote_state_gcs_prefix() -> None:
    assert _held("gcs", {"type": "gcs", "config": {"prefix": "infra/dev/"}})


@pytest.mark.parametrize("workspaces", [{"name": "dev"}, [{"name": "dev"}]])
def test_holds_bare_remote_state_remote_workspaces(workspaces: Any) -> None:
    assert _held("remote", {"type": "remote", "config": {"workspaces": workspaces}})
    assert not _held("remote", {"type": "remote", "config": {"workspaces": "dev"}})


KINDS = ["s3", "azurerm", "gcs", "postgres", "remote"]
SOLO = frozenset({A})


def _recorded_at(kind: str, value: str, *, list_form: bool = False) -> dict[str, Any]:
    backend = _backend(kind)
    field = _location_field(backend.type, backend.get_backend_config())
    assert field is not None
    if field == "workspaces.name":
        workspaces: Any = [{"name": value}] if list_form else {"name": value}
        return {"type": kind, "config": {"workspaces": workspaces}}
    return {"type": kind, "config": {field: value}}


def _derived_for(kind: str, pid: str) -> str:
    backend = _backend(kind)
    location = resolve_backend_location(backend, A, SOLO)
    assert location.field is not None and location.old is not None
    return _derived_value(backend.type, location.field, location.old, pid)


def _held_derived(
    kind: str, recorded: dict[str, Any] | None, backend: BackendConfig | None = None
) -> bool:
    backend = backend or _backend(kind)
    location = resolve_backend_location(backend, A, SOLO)
    return holds_derived_remote_state(location, backend.type, recorded)


@pytest.mark.parametrize("kind", KINDS)
def test_holds_derived_remote_state_true(kind: str) -> None:
    assert _held_derived(kind, _recorded_at(kind, _derived_for(kind, A)))


def test_holds_derived_remote_state_remote_list_form() -> None:
    recorded = _recorded_at("remote", _derived_for("remote", A), list_form=True)
    assert _held_derived("remote", recorded)


def test_holds_derived_remote_state_false_cases() -> None:
    derived = _recorded_at("s3", _derived_for("s3", A))
    assert not _held_derived("s3", None)
    assert not _held_derived("s3", {**derived, "type": "local"})
    assert not _held_derived("s3", {**derived, "type": "gcs"})
    assert not _held_derived("s3", _recorded_at("s3", "infra/dev/terraform.tfstate"))
    assert not _held_derived("s3", _recorded_at("s3", _derived_for("s3", B)))
    assert not _held_derived("s3", {"type": "s3"})
    assert not _held_derived("s3", {"type": "s3", "config": "x"})


def test_holds_derived_remote_state_false_when_auto_moved() -> None:
    backend = _backend("s3")
    location = resolve_backend_location(backend, A, BOTH)
    recorded = _recorded_at("s3", _derived_for("s3", A))
    assert not holds_derived_remote_state(location, backend.type, recorded)


def test_holds_derived_remote_state_false_with_placeholder() -> None:
    backend = _backend("s3", key="infra/{provider}/terraform.tfstate")
    assert not _held_derived("s3", _recorded_at("s3", "infra/opnsense/terraform.tfstate"), backend)


def test_holds_derived_remote_state_for_pinned_provider() -> None:
    backend = _backend("s3", bare_key_provider=B)
    location = resolve_backend_location(backend, B, BOTH)
    assert not location.auto_moved
    recorded = _recorded_at("s3", _derived_for("s3", B))
    assert holds_derived_remote_state(location, backend.type, recorded)


@pytest.mark.parametrize("kind", KINDS)
def test_placeholder_hint_resolves_to_the_derived_location(kind: str) -> None:
    backend = _backend(kind)
    location = resolve_backend_location(backend, A, SOLO)
    assert location.field is not None and location.old is not None
    hint = _placeholder_hint(location.field, location.old)
    field = location.field
    config = backend.get_backend_config()
    if field.startswith("workspaces."):
        config["workspaces"][field.split(".", 1)[1]] = hint
        overrides: dict[str, Any] = {"workspaces": config["workspaces"]}
    else:
        overrides = {field: hint}
    hinted = resolve_backend_location(_backend(kind, **overrides), B, SOLO)
    assert hinted.new == resolve_backend_location(backend, B, BOTH).new


def test_bare_location_warning_text() -> None:
    backend = _backend("s3")
    location = resolve_backend_location(backend, A, SOLO)
    text = bare_location_warning(location, backend.type, env_name="dev", pinned=False)
    parts = (
        A,
        "infra/dev/terraform.tfstate",
        "infra/dev/opnsense/terraform.tfstate",
        "infra/dev/{provider}/terraform.tfstate",
        "terraform init -migrate-state",
        f"generated/dev/terraform/{A}/",
    )
    assert all(part in text for part in parts)
    assert "bare_key_provider" not in text
    pinned = bare_location_warning(location, backend.type, env_name="dev", pinned=True)
    assert "bare_key_provider" in pinned


def test_left_behind_warning_cases() -> None:
    backend = _backend("s3")
    bare = _recorded_at("s3", "infra/dev/terraform.tfstate")
    derived_a = _recorded_at("s3", _derived_for("s3", A))
    moved = resolve_backend_location(backend, B, BOTH)
    solo = resolve_backend_location(backend, A, SOLO)
    assert left_behind_warning(moved, backend, bare, env_name="dev") == migration_warning(
        moved, env_name="dev"
    )
    assert left_behind_warning(solo, backend, derived_a, env_name="dev") == (
        bare_location_warning(solo, backend.type, env_name="dev", pinned=False)
    )
    assert left_behind_warning(solo, backend, bare, env_name="dev") is None
    assert left_behind_warning(moved, backend, None, env_name="dev") is None


def test_assign_backend_peers_returns_every_peer() -> None:
    providers = {A: Mock(renders_terraform_backend=True)}
    locations = assign_backend_peers(providers, [A], _backend("s3"))
    assert [(loc.provider_id, loc.auto_moved) for loc in locations] == [(A, False)]
