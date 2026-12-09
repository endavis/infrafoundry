"""The generated-secret stores: codec, item names, overlay and failure handling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.certs.models import AccountRecord, CertificateStoreError
from infrafoundry.core.config.models import (
    BitwardenBackendConfig,
    EnvironmentConfig,
    SecretBackendsConfig,
    SecretStoreConfig,
)
from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.generated_secrets import (
    BackendGeneratedStore,
    SopsGeneratedStore,
    account_from_secrets,
    apply_generated_store,
    build_generated_store,
    entry_to_fields,
    fields_to_entry,
)
from infrafoundry.core.provider import ResourceConfig
from tests.unit.core.certs.fakes import (
    FakeBackend,
    MemoryWriter,
    certificate_resource,
    host_resource,
)

pytestmark = pytest.mark.unit

SENTINEL = "key-value-SENTINEL-9f3a"  # a fake
ENTRY: dict[str, Any] = {
    "cert_pem": "CERT",
    "key_pem": SENTINEL,
    "names": ["*.example.com", "example.com"],
    "installed_names": [],
    "installed_sha256": "",
    "sha256": "abc",
}


def sops_env() -> EnvironmentConfig:
    return EnvironmentConfig(name="prod")


def bw_env() -> EnvironmentConfig:
    return EnvironmentConfig(
        name="prod",
        secret_store=SecretStoreConfig(backend="bitwarden", item_prefix="if/"),
        secret_backends=SecretBackendsConfig(
            bitwarden=BitwardenBackendConfig(server="https://vault.example.com")
        ),
    )


def test_codec_round_trips_lists_and_empty_strings() -> None:
    fields = entry_to_fields(ENTRY)
    assert fields["names"] == '["*.example.com", "example.com"]'
    assert fields["installed_names"] == "[]"
    assert fields["installed_sha256"] == ""
    assert fields_to_entry(fields) == ENTRY


def test_codec_treats_a_missing_value_as_empty() -> None:
    assert fields_to_entry({"installed_sha256": None, "names": None})["installed_sha256"] == ""
    assert fields_to_entry({"names": None})["names"] == []
    assert entry_to_fields({"a": None})["a"] == ""


def test_codec_rejects_invalid_json_without_the_value() -> None:
    with pytest.raises(SecretError) as err:
        fields_to_entry({"names": f"{SENTINEL}{{"})
    assert SENTINEL not in str(err.value)


def test_item_names() -> None:
    store = BackendGeneratedStore("prod", FakeBackend(), "if/")
    assert store.certificate_item("proxy") == "if/prod/acme-certificate/proxy"
    assert store.account_item("staging") == "if/prod/acme-account/staging"
    with pytest.raises(CertificateStoreError):
        store.certificate_item("a/b")
    with pytest.raises(CertificateStoreError):
        BackendGeneratedStore("a b", FakeBackend(), "if/").certificate_item("x")


def test_the_sops_store_makes_the_writer_calls_the_service_made_before() -> None:
    writer = MemoryWriter()
    store = SopsGeneratedStore("prod", Path("/cfg/envs"), writer)  # type: ignore[arg-type]
    resource = certificate_resource("proxy-cert")
    store.write_certificate(resource, ENTRY)
    store.write_account(AccountRecord(key_pem=SENTINEL, uri="https://acme.example/acct/1"), "prod")
    assert writer.created == [
        (Path("/cfg/envs/prod/proxy/secrets.yaml"), "variables: {}\n"),
        (Path("/cfg/envs/prod/secrets.yaml"), "acme: {}\n"),
    ]
    assert writer.values[("variables", "acme_certificates", "proxy-cert")] == ENTRY
    assert writer.values[("acme", "accounts", "prod")] == {
        "key_pem": SENTINEL,
        "uri": "https://acme.example/acct/1",
    }
    resources = [resource]
    store.overlay(resources)
    assert resources == [resource]


def test_account_from_secrets() -> None:
    secrets = {"acme": {"accounts": {"prod": {"key_pem": "K", "uri": "U"}}}}
    assert account_from_secrets(secrets, "prod") == AccountRecord(key_pem="K", uri="U")
    assert account_from_secrets(secrets, "other") is None
    assert account_from_secrets(None, "prod") is None
    assert account_from_secrets({"acme": {"accounts": {"prod": {"uri": "U"}}}}, "prod") is None


def test_backend_writes_one_item_per_entry_with_a_hidden_key() -> None:
    backend = FakeBackend()
    store = BackendGeneratedStore("prod", backend, "if/")
    store.write_certificate(certificate_resource("proxy"), ENTRY)
    store.write_account(AccountRecord(key_pem=SENTINEL, uri=None), "staging")
    name, fields, hidden, notes = backend.writes[0]
    assert name == "if/prod/acme-certificate/proxy"
    assert fields["key_pem"] == SENTINEL and hidden == ("key_pem",) and notes
    assert backend.writes[1][0] == "if/prod/acme-account/staging"
    assert backend.writes[1][1] == {"key_pem": SENTINEL, "uri": ""}


def test_a_failing_write_raises_a_store_error_without_the_value() -> None:
    backend = FakeBackend()
    backend.error = RuntimeError("bw create failed (exit 1)")
    store = BackendGeneratedStore("prod", backend, "if/")
    with pytest.raises(CertificateStoreError) as err:
        store.write_certificate(certificate_resource("proxy"), ENTRY)
    assert SENTINEL not in str(err.value)
    assert "if/prod/acme-certificate/proxy" in str(err.value)


def test_read_account_prefers_the_backend_and_falls_back_to_secrets() -> None:
    backend = FakeBackend()
    store = BackendGeneratedStore("prod", backend, "if/")
    secrets = {"acme": {"accounts": {"prod": {"key_pem": "SOPS-KEY", "uri": "U1"}}}}
    assert store.read_account(secrets, "prod") == AccountRecord(key_pem="SOPS-KEY", uri="U1")
    backend.items["if/prod/acme-account/prod"] = {"key_pem": "VAULT-KEY", "uri": ""}
    assert store.read_account(secrets, "prod") == AccountRecord(key_pem="VAULT-KEY", uri=None)
    assert store.read_account(None, "other") is None


def test_overlay_backend_entry_wins_and_sops_is_the_fallback() -> None:
    backend = FakeBackend()
    backend.items["if/prod/acme-certificate/in-vault"] = entry_to_fields(ENTRY)
    in_vault = certificate_resource("in-vault", stored={"sha256": "old"})
    in_sops = certificate_resource("in-sops", stored={"sha256": "sops"})
    none_at_all = certificate_resource("none-at-all")
    none_at_all.package_secrets = None
    host = host_resource()
    BackendGeneratedStore("prod", backend, "if/").overlay([in_vault, in_sops, none_at_all, host])
    assert in_vault.package_secrets == {"acme_certificates": {"in-vault": ENTRY}}
    assert in_sops.package_secrets == {"acme_certificates": {"in-sops": {"sha256": "sops"}}}
    assert none_at_all.package_secrets is None
    assert host.package_secrets is None


def test_overlay_keeps_the_other_entries_and_does_not_share_dicts() -> None:
    backend = FakeBackend()
    backend.items["if/prod/acme-certificate/a"] = entry_to_fields(ENTRY)
    shared: dict[str, Any] = {"acme_certificates": {"b": {"sha256": "b"}}, "other": 1}
    a = certificate_resource("a")
    a.package_secrets = shared
    BackendGeneratedStore("prod", backend, "if/").overlay([a])
    assert a.package_secrets == {
        "acme_certificates": {"a": ENTRY, "b": {"sha256": "b"}},
        "other": 1,
    }
    assert shared == {"acme_certificates": {"b": {"sha256": "b"}}, "other": 1}


def test_overlay_makes_one_backend_read_and_none_without_certificates() -> None:
    backend = FakeBackend()
    store = BackendGeneratedStore("prod", backend, "if/")
    store.overlay([host_resource()])
    assert backend.reads == []
    store.overlay([certificate_resource("a"), certificate_resource("b")])
    assert backend.reads == ["if/prod/acme-certificate/"]


def test_overlay_backend_error_fails_closed_without_values() -> None:
    backend = FakeBackend()
    backend.error = RuntimeError("bw list failed (exit 1)")
    with pytest.raises(SecretError) as err:
        BackendGeneratedStore("prod", backend, "if/").overlay([certificate_resource("a")])
    assert "bw list failed" in str(err.value)


def test_apply_builds_no_backend_for_sops_or_without_certificates() -> None:
    built: list[EnvironmentConfig] = []

    def factory(config: EnvironmentConfig) -> FakeBackend:
        built.append(config)
        return FakeBackend()

    apply_generated_store(sops_env(), "prod", [certificate_resource("a")], factory)
    apply_generated_store(bw_env(), "prod", [host_resource()], factory)
    assert built == []
    apply_generated_store(bw_env(), "prod", [certificate_resource("a")], factory)
    assert len(built) == 1


def test_apply_overlays_through_the_factory() -> None:
    backend = FakeBackend()
    backend.items["if/prod/acme-certificate/a"] = entry_to_fields(ENTRY)
    resources: list[ResourceConfig] = [certificate_resource("a"), host_resource()]
    apply_generated_store(bw_env(), "prod", resources, lambda _c: backend)
    assert resources[0].package_secrets == {"acme_certificates": {"a": ENTRY}}


def test_a_failing_factory_becomes_a_secret_error() -> None:
    def factory(config: EnvironmentConfig) -> FakeBackend:
        raise RuntimeError("could not start")

    with pytest.raises(SecretError, match="could not set up"):
        build_generated_store(bw_env(), "prod", Path("."), MemoryWriter(), factory)  # type: ignore[arg-type]


def test_build_returns_the_store_the_setting_selects() -> None:
    writer = MemoryWriter()
    assert isinstance(
        build_generated_store(sops_env(), "prod", Path("."), writer),  # type: ignore[arg-type]
        SopsGeneratedStore,
    )
    built = build_generated_store(
        bw_env(),
        "prod",
        Path("."),
        writer,  # type: ignore[arg-type]
        lambda _c: FakeBackend(),
    )
    assert isinstance(built, BackendGeneratedStore)
