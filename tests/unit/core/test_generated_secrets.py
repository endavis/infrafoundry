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
    apply_device_host_key_store,
    apply_generated_store,
    apply_host_key_store,
    build_generated_store,
    entry_to_fields,
    fields_to_entry,
    reserved_item_prefix,
    uses_secret_backend,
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


# --- SSH host keys (#1868) ---

PRIVATE = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nHOSTKEY-SENTINEL-9f3a\n"
PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleExampleExampleExampleExampleEx"


def vm(name: str = "vm-01") -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="vm",
        provider="proxmox",
        config={"ssh_host_key": {"address": "192.0.2.10"}},
        package_name="demo",
        package_path="proxmox/demo",
        package_secrets=None,
    )


def host_store(backend: FakeBackend) -> BackendGeneratedStore:
    return BackendGeneratedStore("prod", backend, "if/")


def test_host_key_item_names() -> None:
    store = host_store(FakeBackend())

    assert store.host_key_item("vm-01") == "if/prod/ssh-host-key/vm-01"
    assert store.device_host_key_item("office") == "if/prod/ssh-host-key/openwrt/office"
    with pytest.raises(SecretError):
        store.host_key_item("a/b")
    with pytest.raises(SecretError):
        store.device_host_key_item("")


def test_backend_writes_a_generated_key_with_the_private_key_hidden() -> None:
    backend = FakeBackend()

    host_store(backend).write_host_key(vm(), {"ed25519_private": PRIVATE, "ed25519_public": PUBLIC})

    name, fields, hidden, _notes = backend.writes[0]
    assert name == "if/prod/ssh-host-key/vm-01"
    assert fields == {"ed25519_private": PRIVATE, "ed25519_public": PUBLIC}
    assert hidden == ("ed25519_private",)


def test_backend_writes_public_only_pins() -> None:
    backend = FakeBackend()
    store = host_store(backend)

    store.write_host_key(vm(), {"ed25519_public": PUBLIC})
    store.write_device_host_key("office", {"ed25519_public": PUBLIC})

    assert [w[0] for w in backend.writes] == [
        "if/prod/ssh-host-key/vm-01",
        "if/prod/ssh-host-key/openwrt/office",
    ]
    assert all(w[1] == {"ed25519_public": PUBLIC} for w in backend.writes)


def test_a_failed_host_key_write_raises_secret_error_without_the_key() -> None:
    backend = FakeBackend()
    backend.error = RuntimeError("bw create item failed (exit 1)")
    store = host_store(backend)

    with pytest.raises(SecretError) as vm_error:
        store.write_host_key(vm(), {"ed25519_private": PRIVATE})
    with pytest.raises(SecretError) as device_error:
        store.write_device_host_key("office", {"ed25519_public": PUBLIC})

    assert "HOSTKEY-SENTINEL" not in str(vm_error.value)
    assert "bw create item failed" in str(device_error.value)


def test_sops_store_writes_host_keys_where_the_cli_always_did(tmp_path: Path) -> None:
    from unittest.mock import patch

    store = SopsGeneratedStore("dev", tmp_path / "envs", MemoryWriter())  # type: ignore[arg-type]
    base = "infrafoundry.core.ssh_host_key_store"
    with (
        patch(f"{base}.ensure_secrets_file") as ensure,
        patch(f"{base}.write_entry") as write,
    ):
        store.write_host_key(vm(), {"ed25519_public": PUBLIC})
        store.write_device_host_key("office", {"ed25519_public": PUBLIC})

    pkg = tmp_path / "envs" / "dev" / "proxmox/demo" / "secrets.yaml"
    env_path = tmp_path / "envs" / "dev" / "secrets.yaml"
    assert ensure.call_args_list[0].args == (pkg, tmp_path)
    assert write.call_args_list[0].args == (pkg, "vm-01", {"ed25519_public": PUBLIC})
    assert ensure.call_args_list[1].args == (env_path, tmp_path)
    assert ensure.call_args_list[1].kwargs == {"initial": "ssh_host_keys: {}\n"}
    assert write.call_args_list[1].kwargs == {"index": '["ssh_host_keys"]["openwrt"]["office"]'}


def test_host_key_overlay_vault_wins_and_other_keys_survive() -> None:
    backend = FakeBackend()
    backend.items["if/prod/ssh-host-key/vm-01"] = {"ed25519_public": PUBLIC}
    secrets = {
        "ssh_host_keys": {"vm-01": {"ed25519_public": "old"}, "vm-02": {"ed25519_public": "kept"}},
        "other": 1,
    }

    merged = apply_host_key_store(bw_env(), "prod", [vm()], secrets, lambda _cfg: backend)

    assert merged is not None
    assert merged["ssh_host_keys"]["vm-01"] == {"ed25519_public": PUBLIC}
    assert merged["ssh_host_keys"]["vm-02"] == {"ed25519_public": "kept"}
    assert merged["other"] == 1
    assert secrets["ssh_host_keys"]["vm-01"] == {"ed25519_public": "old"}  # type: ignore[index]  # not mutated
    assert backend.reads == ["if/prod/ssh-host-key/"]


def test_host_key_overlay_falls_back_to_sops_and_keeps_none() -> None:
    backend = FakeBackend()
    secrets = {"ssh_host_keys": {"vm-01": {"ed25519_public": "sops"}}}

    assert apply_host_key_store(bw_env(), "prod", [vm()], secrets, lambda _c: backend) is secrets
    assert apply_host_key_store(bw_env(), "prod", [vm()], None, lambda _c: backend) is None


def test_host_key_overlay_ignores_device_items_and_invalid_names() -> None:
    backend = FakeBackend()
    backend.items["if/prod/ssh-host-key/openwrt/office"] = {"ed25519_public": PUBLIC}

    assert (
        apply_host_key_store(bw_env(), "prod", [vm("openwrt"), vm("a/b")], None, lambda _c: backend)
        is None
    )


def test_host_key_overlay_builds_no_backend_when_not_needed() -> None:
    def factory(_cfg: EnvironmentConfig) -> FakeBackend:
        raise AssertionError("no backend expected")

    plain = ResourceConfig(name="x", type="vm", provider="proxmox", config={})
    assert apply_host_key_store(sops_env(), "prod", [vm()], None, factory) is None
    assert apply_host_key_store(bw_env(), "prod", [plain], None, factory) is None
    env = EnvironmentConfig(name="prod")
    assert apply_host_key_store(env, "prod", [vm()], {"a": 1}, factory) == {"a": 1}
    apply_device_host_key_store(sops_env(), "prod", factory)


def test_host_key_overlay_backend_error_raises_without_values() -> None:
    backend = FakeBackend()
    backend.error = RuntimeError("bw list items failed (exit 1)")

    with pytest.raises(SecretError) as error:
        apply_host_key_store(bw_env(), "prod", [vm()], None, lambda _c: backend)

    assert "HOSTKEY-SENTINEL" not in str(error.value)


def test_device_host_key_overlay_overrides_and_falls_back() -> None:
    backend = FakeBackend()
    backend.items["if/prod/ssh-host-key/openwrt/office"] = {"ed25519_public": PUBLIC}
    backend.items["if/prod/ssh-host-key/openwrt/bad/name"] = {"ed25519_public": "x"}
    env = bw_env()
    env.secrets = {
        "ssh_host_keys": {
            "openwrt": {"office": {"ed25519_public": "old"}, "garage": {"ed25519_public": "sops"}}
        },
    }
    original = env.secrets

    apply_device_host_key_store(env, "prod", lambda _c: backend)

    assert env.secrets is not None
    devices = env.secrets["ssh_host_keys"]["openwrt"]
    assert devices["office"] == {"ed25519_public": PUBLIC}
    assert devices["garage"] == {"ed25519_public": "sops"}
    assert "bad/name" not in devices
    assert original["ssh_host_keys"]["openwrt"]["office"] == {"ed25519_public": "old"}
    assert backend.reads == ["if/prod/ssh-host-key/openwrt/"]


def test_uses_secret_backend() -> None:
    assert uses_secret_backend(bw_env())
    assert not uses_secret_backend(sops_env())


@pytest.mark.parametrize(
    ("store", "backend", "expected"),
    [
        (SecretStoreConfig(backend="bitwarden"), "bitwarden", "infrafoundry/"),
        (
            SecretStoreConfig(backend="bitwarden", item_prefix="gen-"),
            "bitwarden",
            "gen-prod/",
        ),
        (SecretStoreConfig(backend="bitwarden", item_prefix=""), "bitwarden", "prod/"),
        (SecretStoreConfig(backend="sops"), "sops", None),
        (SecretStoreConfig(backend="sops"), "bitwarden", None),
        (None, "bitwarden", None),
        (SecretStoreConfig(backend="bitwarden"), "vault", None),
    ],
)
def test_reserved_item_prefix(
    store: SecretStoreConfig | None, backend: str, expected: str | None
) -> None:
    env_config = bw_env().model_copy(update={"secret_store": store})
    assert reserved_item_prefix(env_config, "prod", backend) == expected
