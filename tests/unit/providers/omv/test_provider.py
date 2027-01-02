"""OmvProvider: metadata, install delegation, served check and registration."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from infrafoundry.core.certs.install import CertificateTarget
from infrafoundry.core.certs.keys import der_sha256
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.core.protocols import ChecksServedCertificate, InstallsCertificate
from infrafoundry.providers.omv import OmvProvider, register
from infrafoundry.providers.omv.settings import OmvSettings, OmvSettingsError

pytestmark = pytest.mark.unit

SETTINGS = OmvSettings("https://192.0.2.10", "admin", "pw-example-0123", https_port=443)


def _target(env: str | None = "test", **kw: object) -> CertificateTarget:
    return CertificateTarget(
        provider="omv",
        resource="omv",
        key_path="",
        verify_server_name="nas-a.example.com",
        env=env,
        **kw,  # type: ignore[arg-type]
    )


def _provider(tmp_path: Path) -> OmvProvider:
    provider = OmvProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def test_register_metadata() -> None:
    meta = register()
    assert meta.name == "omv"
    assert meta.resource_types == ["nfs_share"]
    assert meta.provider_class is OmvProvider
    assert meta.cli_registration is None


def test_the_provider_declares_nfs_shares(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    assert provider.get_resource_types() == ["nfs_share"]
    assert provider.get_terraform_resource_types() == {"nfs_share": ["omv_nfs_share"]}
    assert provider.validate_config({}) and not provider.validate_config([])  # type: ignore[arg-type]


def test_generate_methods_create_the_directories(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    provider.generate_terraform([])
    provider.generate_ansible([])
    assert provider.terraform_dir.is_dir() and provider.ansible_dir.is_dir()


def test_it_implements_the_certificate_hooks(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    assert isinstance(provider, InstallsCertificate)
    assert isinstance(provider, ChecksServedCertificate)


def test_install_delegates_to_the_installer(tmp_path: Path) -> None:
    with (
        patch("infrafoundry.providers.omv.load_settings", return_value=SETTINGS) as load,
        patch("infrafoundry.providers.omv.OmvCertificateInstaller") as installer,
    ):
        _provider(tmp_path).install_certificate(_target(), "leaf", "chain", "key")

    load.assert_called_once_with(tmp_path, "test")
    installer.assert_called_once_with(SETTINGS)
    installer.return_value.install.assert_called_once_with(_target(), "leaf", "chain", "key")


def test_the_install_needs_an_environment(tmp_path: Path) -> None:
    with pytest.raises(CertificateInstallError, match="environment"):
        _provider(tmp_path).install_certificate(_target(None), "leaf", "chain", "key")


def test_unusable_settings_fail_the_install(tmp_path: Path) -> None:
    error = OmvSettingsError("provider_settings.omv is missing: password")
    with (
        patch("infrafoundry.providers.omv.load_settings", side_effect=error),
        pytest.raises(CertificateInstallError, match=r"omv settings are unusable.*password"),
    ):
        _provider(tmp_path).install_certificate(_target(), "leaf", "chain", "key")


def test_serves_certificate_compares_the_served_hash(tmp_path: Path) -> None:
    der = b"served-der"
    with (
        patch("infrafoundry.providers.omv.load_settings", return_value=SETTINGS),
        patch("infrafoundry.providers.omv.fetch_served_der", return_value=der) as fetch,
    ):
        provider = _provider(tmp_path)
        assert provider.serves_certificate(_target(), der_sha256(der)) is True
        assert provider.serves_certificate(_target(), "00" * 32) is False
        provider.serves_certificate(_target(verify_port=8443), "x")

    assert fetch.call_args_list[0].args == ("192.0.2.10", 443, "nas-a.example.com")
    assert fetch.call_args_list[2].args == ("192.0.2.10", 8443, "nas-a.example.com")


def test_serves_certificate_is_true_without_a_server_name(tmp_path: Path) -> None:
    target = CertificateTarget(provider="omv", resource="omv", key_path="", env="test")
    with patch("infrafoundry.providers.omv.load_settings", return_value=SETTINGS):
        assert _provider(tmp_path).serves_certificate(target, "x") is True


def test_serves_certificate_needs_an_environment(tmp_path: Path) -> None:
    with pytest.raises(CertificateInstallError, match="environment"):
        _provider(tmp_path).serves_certificate(_target(None), "x")


def test_the_orchestrator_registers_the_provider(tmp_path: Path) -> None:
    from infrafoundry.cli.main import _get_orchestrator

    orchestrator = _get_orchestrator(tmp_path)
    provider = orchestrator.providers["omv"]
    assert isinstance(provider, OmvProvider)
    assert isinstance(provider, InstallsCertificate)


def test_generate_terraform_writes_the_empty_block(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    provider.generate_terraform([])
    written = next((tmp_path / "generated").rglob("main.tf"))
    assert "terraform {}" in written.read_text()


def test_only_nfs_shares_are_deletable() -> None:
    assert OmvProvider.deletable_types() == {"nfs_share"}
