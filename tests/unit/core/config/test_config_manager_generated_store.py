"""``ConfigManager`` overlays generated secrets from the configured ``secret_store``."""

from __future__ import annotations

import json
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.config.config_manager import ConfigManager
from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.generated_secrets import entry_to_fields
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
