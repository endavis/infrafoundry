"""``ConfigManager`` overlays generated secrets from the configured ``secret_store``."""

from __future__ import annotations

import json
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from infrafoundry.core.config.config_manager import ConfigManager
from infrafoundry.core.config.host_key_scope import HostKeyScope, host_key_scope
from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.generated_secrets import entry_to_fields
from infrafoundry.core.secrets.provider import SecretProvider
from infrafoundry.secrets.backends.bitwarden import close_bitwarden_sessions
from tests.unit.core.certs.fakes import certificate_resource, host_resource
from tests.unit.secrets.bw_stub import SERVER, StubBw, install_stub

pytestmark = pytest.mark.unit

ENTRY = {"sha256": "abc", "installed_sha256": "abc", "names": ["example.com"]}
BW_SETTINGS = (
    "name: prod\n"
    "secret_store:\n  backend: bitwarden\n  item_prefix: if/\n"
    f"secret_backends:\n  bitwarden:\n    server: {SERVER}\n"
)


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("INFRAFOUNDRY_IAC_TOOL", raising=False)
    close_bitwarden_sessions()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        yield
    close_bitwarden_sessions()


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StubBw:
    return install_stub(tmp_path, monkeypatch)


def manager(tmp_path: Path, settings: str) -> ConfigManager:
    env_dir = tmp_path / "envs" / "prod"
    (env_dir / "resources").mkdir(parents=True)
    (env_dir / "settings.yaml").write_text(settings)
    (env_dir / "resources" / "certs.yaml").write_text("placeholder: true\n")
    return ConfigManager(tmp_path / "envs")


def loaded(with_certificate: bool = True) -> Any:
    resources = [host_resource()]
    if with_certificate:
        resources.append(certificate_resource("proxy-cert", stored={"sha256": "from-sops"}))
    return patch(
        "infrafoundry.core.config.resource_centric_loader.ResourceCentricLoader._load_single_file",
        side_effect=lambda _f: [r.model_copy(deep=True) for r in resources],
    )


def vault_item(stub: StubBw, name: str, entry: dict[str, Any]) -> None:
    data = json.loads(stub.fixture.read_text(encoding="utf-8"))
    fields = [{"name": k, "value": v, "type": 0} for k, v in entry_to_fields(entry).items()]
    data["items"].append(
        {"id": "dddddddd-dddd-4ddd-8ddd-dddddddddddd", "name": name, "fields": fields}
    )
    stub.fixture.write_text(json.dumps(data), encoding="utf-8")


def cert_entry(resources: list[Any]) -> dict[str, Any]:
    cert = next(r for r in resources if r.type == "certificate")
    return dict(cert.package_secrets["acme_certificates"]["proxy-cert"])


def test_the_vault_entry_overrides_the_sops_entry(tmp_path: Path, stub: StubBw) -> None:
    vault_item(stub, "if/prod/acme-certificate/proxy-cert", ENTRY)
    with loaded():
        resources = manager(tmp_path, BW_SETTINGS).get_all_resources_all_providers("prod")
    assert cert_entry(resources) == ENTRY


def test_the_sops_entry_is_the_fallback(tmp_path: Path, stub: StubBw) -> None:
    with loaded():
        resources = manager(tmp_path, BW_SETTINGS).get_all_resources_all_providers("prod")
    assert cert_entry(resources) == {"sha256": "from-sops"}


def test_the_second_call_is_a_cache_hit_without_another_bw_call(
    tmp_path: Path, stub: StubBw
) -> None:
    vault_item(stub, "if/prod/acme-certificate/proxy-cert", ENTRY)
    mgr = manager(tmp_path, BW_SETTINGS)
    with loaded():
        mgr.get_all_resources_all_providers("prod")
        before = len(stub.calls())
        again = mgr.get_all_resources_all_providers("prod")
    assert len(stub.calls()) == before
    assert cert_entry(again) == ENTRY


def test_get_all_resources_for_a_provider_is_overlaid_too(tmp_path: Path, stub: StubBw) -> None:
    vault_item(stub, "if/prod/acme-certificate/proxy-cert", ENTRY)
    with loaded():
        resources = manager(tmp_path, BW_SETTINGS).get_all_resources("prod", "acme")
    assert cert_entry(resources) == ENTRY


def test_no_bw_call_without_the_setting(tmp_path: Path, stub: StubBw) -> None:
    with loaded():
        resources = manager(tmp_path, "name: prod\n").get_all_resources_all_providers("prod")
    assert cert_entry(resources) == {"sha256": "from-sops"}
    assert stub.calls() == []


def test_no_bw_call_without_a_certificate_resource(tmp_path: Path, stub: StubBw) -> None:
    with loaded(with_certificate=False):
        manager(tmp_path, BW_SETTINGS).get_all_resources_all_providers("prod")
    assert stub.calls() == []


def test_a_backend_failure_fails_closed(
    tmp_path: Path, stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STUB_BW_FAIL", "list")
    with loaded(), pytest.raises(SecretError, match="bw list failed"):
        manager(tmp_path, BW_SETTINGS).get_all_resources_all_providers("prod")


# --- certificate scope (#1984) ---


def _scoped_cert_load(tmp_path: Path, scope: HostKeyScope) -> Any:
    with loaded(), host_key_scope(scope):
        return manager(tmp_path, BW_SETTINGS).get_all_resources_all_providers("prod")


def test_a_scope_away_from_a_certificate_reads_no_vault_entry(
    tmp_path: Path, stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STUB_BW_FAIL", "list")
    vault_item(stub, "if/prod/acme-certificate/proxy-cert", ENTRY)
    resources = _scoped_cert_load(tmp_path, HostKeyScope(providers=frozenset({"kubernetes"})))
    assert cert_entry(resources) == {"sha256": "from-sops"}
    assert stub.calls() == []


@pytest.mark.parametrize(
    "scope",
    [
        HostKeyScope(providers=frozenset({"host"})),
        HostKeyScope(providers=frozenset({"acme"})),
        HostKeyScope(packages=frozenset({"proxy"})),
        HostKeyScope(resources=frozenset({"proxy-cert"})),
    ],
    ids=["target-provider", "acme-provider", "package-name", "resource-name"],
)
def test_a_scope_covering_a_certificate_overlays_it(
    tmp_path: Path, stub: StubBw, scope: HostKeyScope
) -> None:
    vault_item(stub, "if/prod/acme-certificate/proxy-cert", ENTRY)
    assert cert_entry(_scoped_cert_load(tmp_path, scope)) == ENTRY


def test_a_scope_on_another_instance_of_the_target_provider_overlays(
    tmp_path: Path, stub: StubBw
) -> None:
    vault_item(stub, "if/prod/acme-certificate/proxy-cert", ENTRY)
    scope = HostKeyScope(providers=frozenset({"host@cluster1"}))
    assert cert_entry(_scoped_cert_load(tmp_path, scope)) == ENTRY


# --- SSH host keys (#1868) ---

HK_PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleExampleExampleExampleExampleEx"
HK_SOPS_PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISopsSopsSopsSopsSopsSopsSopsSopsSop"
HK_PRIVATE = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nHOSTKEY-SENTINEL-9f3a\n"


class PlainSecrets(SecretProvider):
    """Reads ``secrets.yaml`` as plain YAML, so no ``sops`` binary is needed."""

    def load_secret(self, location: str | Path) -> dict[str, Any]:
        data = yaml.safe_load(Path(location).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}

    def save_secret(self, location: str | Path, data: dict[str, Any]) -> None:
        raise NotImplementedError


def host_key_manager(
    tmp_path: Path, settings: str, with_ssh_host_key: bool = True
) -> ConfigManager:
    env_dir = tmp_path / "envs" / "prod"
    package = env_dir / "proxmox" / "app"
    package.mkdir(parents=True)
    (env_dir / "settings.yaml").write_text(settings)
    (package / "infrafoundry.yml").write_text(yaml.dump({"name": "app", "resources": ["vm.yaml"]}))
    block = "    ssh_host_key:\n      address: 192.0.2.10\n" if with_ssh_host_key else ""
    (package / "vm.yaml").write_text(f"vm:\n  - name: vm-01\n{block}")
    secrets = {
        "variables": {"ssh_host_keys": {"vm-01": {"ed25519_public": HK_SOPS_PUBLIC}}},
    }
    (package / "secrets.yaml").write_text(yaml.dump(secrets))
    return ConfigManager(tmp_path / "envs", secret_provider=PlainSecrets())


def host_key_item(stub: StubBw, name: str, entry: dict[str, Any]) -> None:
    vault_item(stub, name, entry)


def test_the_vault_host_key_reaches_package_secrets_and_known_hosts(
    tmp_path: Path, stub: StubBw
) -> None:
    host_key_item(
        stub,
        "if/prod/ssh-host-key/vm-01",
        {"ed25519_private": HK_PRIVATE, "ed25519_public": HK_PUBLIC},
    )
    manager_ = host_key_manager(tmp_path, BW_SETTINGS)

    resources = manager_.get_all_resources("prod", "proxmox")

    vm = next(r for r in resources if r.name == "vm-01")
    entry = (vm.package_secrets or {})["ssh_host_keys"]["vm-01"]
    assert entry["ed25519_public"] == HK_PUBLIC
    assert entry["ed25519_private"] == HK_PRIVATE
    _res, _events, variables = manager_.provider_centric._package_loader.load_package(
        tmp_path / "envs" / "prod" / "proxmox" / "app", "proxmox", "prod"
    )
    assert variables["ssh_known_hosts"] == f"vm-01,192.0.2.10 {HK_PUBLIC}"


def test_the_sops_host_key_is_the_fallback(tmp_path: Path, stub: StubBw) -> None:
    resources = host_key_manager(tmp_path, BW_SETTINGS).get_all_resources("prod", "proxmox")

    vm = next(r for r in resources if r.name == "vm-01")
    assert (vm.package_secrets or {})["ssh_host_keys"]["vm-01"]["ed25519_public"] == HK_SOPS_PUBLIC


def test_no_bw_call_without_ssh_host_key_resources_or_setting(tmp_path: Path, stub: StubBw) -> None:
    host_key_manager(tmp_path, BW_SETTINGS, with_ssh_host_key=False).get_all_resources(
        "prod", "proxmox"
    )
    assert stub.calls() == []


def test_no_bw_call_for_host_keys_without_the_setting(tmp_path: Path, stub: StubBw) -> None:
    host_key_manager(tmp_path, "name: prod\n").get_all_resources("prod", "proxmox")
    assert stub.calls() == []


def test_a_scoped_load_never_reads_the_vault_for_out_of_scope_packages(
    tmp_path: Path, stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1984: a command scoped away from the package must not need the vault."""
    monkeypatch.setenv("STUB_BW_FAIL", "list")
    manager_ = host_key_manager(tmp_path, BW_SETTINGS)

    with host_key_scope(HostKeyScope(providers=frozenset({"kubernetes"}))):
        resources = manager_.get_all_resources_all_providers("prod")

    vm = next(r for r in resources if r.name == "vm-01")
    assert (vm.package_secrets or {})["ssh_host_keys"]["vm-01"]["ed25519_public"] == HK_SOPS_PUBLIC
    assert stub.calls() == []


def test_a_scoped_load_is_not_reused_by_an_unscoped_one(tmp_path: Path, stub: StubBw) -> None:
    manager_ = host_key_manager(tmp_path, BW_SETTINGS)
    with host_key_scope(HostKeyScope(providers=frozenset({"kubernetes"}))):
        manager_.get_all_resources_all_providers("prod")
    assert stub.calls() == []

    manager_.get_all_resources_all_providers("prod")

    assert manager_.cache_stats()["resources_misses"] == 2
    assert stub.calls() != []


def test_a_backend_failure_while_loading_host_keys_fails_closed(
    tmp_path: Path, stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STUB_BW_FAIL", "list")
    with pytest.raises(SecretError, match="bw list failed"):
        host_key_manager(tmp_path, BW_SETTINGS).get_all_resources("prod", "proxmox")
