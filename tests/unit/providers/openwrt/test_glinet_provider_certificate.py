"""``OpenWrtProvider`` certificate hooks: install, served check and plan warnings (#1687)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.certs.install import CertificateTarget, parse_target
from infrafoundry.core.certs.models import LETSENCRYPT_PRODUCTION, CertificateInstallError
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.protocols import ChecksServedCertificate, InstallsCertificate
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.openwrt.settings import OpenWrtSettings, OpenWrtSettingsError

pytestmark = pytest.mark.unit

SHA = "cd" * 32
NAMES = ["router-a.example.com"]
FLAT: dict[str, Any] = {"address": "192.0.2.2", "web_port": 8443}
MANY: dict[str, Any] = {
    "primary": "router-a",
    "devices": {
        "router-a": {"address": "192.0.2.2"},
        "router-b": {"address": "192.0.2.3", "web_port": 9443},
    },
}
SSH = OpenWrtSettings(address="192.0.2.2")


def provider(tmp_path: Path, name: str = "openwrt") -> OpenWrtProvider:
    device = name.partition("@")[2] or None
    return OpenWrtProvider(tmp_path, tmp_path / "generated", device=device)


def target(env: str | None = "test", **raw: Any) -> CertificateTarget:
    parsed = parse_target({"provider": "openwrt", **raw}, NAMES)
    return CertificateTarget(**{**parsed.__dict__, "env": env})


def env_of(settings: dict[str, Any]) -> EnvironmentConfig:
    return EnvironmentConfig(name="test", provider_settings={"openwrt": settings})


def manager(settings: dict[str, Any], resources: list[ResourceConfig] | None = None) -> Any:
    patcher = patch("infrafoundry.core.config.ConfigManager")
    mocked = patcher.start()
    mocked.return_value.load_environment.return_value = env_of(settings)
    mocked.return_value.get_all_resources_all_providers.return_value = resources or []
    return patcher


@pytest.fixture
def config() -> Any:
    patchers: list[Any] = []

    def start(settings: dict[str, Any], resources: list[ResourceConfig] | None = None) -> None:
        patchers.append(manager(settings, resources))

    yield start
    for patcher in patchers:
        patcher.stop()


def cert(name: str, device: str | None, sha: str = SHA) -> ResourceConfig:
    tgt: dict[str, Any] = {"provider": "openwrt"}
    if device:
        tgt["device"] = device
    entry = {
        "sha256": sha,
        "installed_sha256": sha,
        "directory": LETSENCRYPT_PRODUCTION,
        "not_after": (dt.datetime.now(dt.UTC) + dt.timedelta(days=30)).isoformat(),
    }
    return ResourceConfig(
        name=name,
        type="certificate",
        provider="acme",
        config={"names": [f"{name}.example.com"], "target": tgt},
        package_secrets={"acme_certificates": {name: entry}},
    )


def test_the_provider_implements_both_certificate_protocols(tmp_path: Path) -> None:
    assert isinstance(provider(tmp_path), InstallsCertificate)
    assert isinstance(provider(tmp_path), ChecksServedCertificate)


# -- install_certificate ----------------------------------------------------------------


def test_install_builds_the_installer_from_the_devices_settings(
    tmp_path: Path, config: Any
) -> None:
    config(MANY)
    with (
        patch("infrafoundry.providers.openwrt.load_settings", return_value=SSH) as load,
        patch("infrafoundry.providers.openwrt.GlinetCertificateInstaller") as installer,
    ):
        provider(tmp_path).install_certificate(target(device="router-b"), "C", "H", "K")
    load.assert_called_once_with(tmp_path, "test", "openwrt@router-b")
    installer.assert_called_once_with(SSH, 9443)
    installer.return_value.install.assert_called_once()
    assert installer.return_value.install.call_args.args[1:] == ("C", "H", "K")


def test_install_uses_the_default_web_port_and_the_plain_provider_without_a_device(
    tmp_path: Path, config: Any
) -> None:
    config({"address": "192.0.2.2"})
    with (
        patch("infrafoundry.providers.openwrt.load_settings", return_value=SSH) as load,
        patch("infrafoundry.providers.openwrt.GlinetCertificateInstaller") as installer,
    ):
        provider(tmp_path).install_certificate(target(), "C", "H", "K")
    load.assert_called_once_with(tmp_path, "test", "openwrt")
    installer.assert_called_once_with(SSH, 443)


def test_install_needs_an_environment(tmp_path: Path) -> None:
    with pytest.raises(CertificateInstallError, match="environment"):
        provider(tmp_path).install_certificate(target(env=None), "C", "H", "K")


def test_install_maps_unusable_settings(tmp_path: Path, config: Any) -> None:
    config(FLAT)
    with (
        patch(
            "infrafoundry.providers.openwrt.load_settings",
            side_effect=OpenWrtSettingsError("missing: address"),
        ),
        pytest.raises(CertificateInstallError, match="openwrt settings are unusable"),
    ):
        provider(tmp_path).install_certificate(target(), "C", "H", "K")


def test_install_refuses_a_device_without_a_devices_map(tmp_path: Path, config: Any) -> None:
    config(FLAT)
    with pytest.raises(CertificateInstallError, match="declares no devices"):
        provider(tmp_path).install_certificate(target(device="router-a"), "C", "H", "K")


# -- serves_certificate -----------------------------------------------------------------


def test_serves_certificate_compares_the_served_hash(tmp_path: Path, config: Any) -> None:
    config(FLAT)
    with (
        patch("infrafoundry.providers.openwrt.load_settings", return_value=SSH),
        patch("infrafoundry.providers.openwrt.served_sha256", return_value=SHA) as served,
    ):
        assert provider(tmp_path).serves_certificate(target(), SHA) is True
        assert provider(tmp_path).serves_certificate(target(), "00" * 32) is False
    served.assert_called_with("192.0.2.2", 8443, "router-a.example.com")


def test_serves_certificate_prefers_the_explicit_verify_port(tmp_path: Path, config: Any) -> None:
    config(FLAT)
    with (
        patch("infrafoundry.providers.openwrt.load_settings", return_value=SSH),
        patch("infrafoundry.providers.openwrt.served_sha256", return_value=SHA) as served,
    ):
        provider(tmp_path).serves_certificate(target(verify={"port": 7443}), SHA)
    assert served.call_args.args[1] == 7443


def test_serves_certificate_lets_an_unreachable_router_raise(tmp_path: Path, config: Any) -> None:
    config(FLAT)
    with (
        patch("infrafoundry.providers.openwrt.load_settings", return_value=SSH),
        patch("infrafoundry.providers.openwrt.served_sha256", side_effect=OSError("down")),
        pytest.raises(OSError),
    ):
        provider(tmp_path).serves_certificate(target(), SHA)


def test_serves_certificate_needs_an_environment(tmp_path: Path) -> None:
    with pytest.raises(CertificateInstallError):
        provider(tmp_path).serves_certificate(target(env=None), SHA)


# -- certificate_plan_lines -------------------------------------------------------------


def test_a_matching_certificate_gives_no_line(tmp_path: Path, config: Any) -> None:
    config(FLAT, [cert("router-a", None)])
    with patch.object(OpenWrtProvider, "serves_certificate", return_value=True):
        assert provider(tmp_path).certificate_plan_lines("test") == []


def test_a_mismatch_warns_and_names_the_renew_command(tmp_path: Path, config: Any) -> None:
    config(FLAT, [cert("router-a", None)])
    with patch.object(OpenWrtProvider, "serves_certificate", return_value=False):
        lines = provider(tmp_path).certificate_plan_lines("test")
    assert len(lines) == 1
    line, warning = lines[0]
    assert warning is True
    assert "certificate 'router-a'" in line
    assert "foundry certs renew --env test" in line


def test_a_failed_check_is_a_warning_without_detail(tmp_path: Path, config: Any) -> None:
    config(FLAT, [cert("router-a", None)])
    with patch.object(OpenWrtProvider, "serves_certificate", side_effect=OSError("10.0.0.1")):
        lines = provider(tmp_path).certificate_plan_lines("test")
    assert lines == [
        ("certificate 'router-a': could not check what the router serves: OSError", True)
    ]


def test_only_this_devices_certificates_are_checked(tmp_path: Path, config: Any) -> None:
    config(MANY, [cert("a", "router-a"), cert("b", "router-b")])
    served = MagicMock(return_value=False)
    with patch.object(OpenWrtProvider, "serves_certificate", served):
        lines = provider(tmp_path, "openwrt@router-b").certificate_plan_lines("test")
    assert [ln for ln, _ in lines if "'b'" in ln] and not [ln for ln, _ in lines if "'a'" in ln]
    assert served.call_count == 1
    assert served.call_args.args[0].device == "router-b"
    assert served.call_args.args[0].env == "test"


def test_a_device_without_certificates_is_not_contacted(tmp_path: Path, config: Any) -> None:
    config(FLAT, [])
    served = MagicMock()
    with patch.object(OpenWrtProvider, "serves_certificate", served):
        assert provider(tmp_path).certificate_plan_lines("test") == []
    served.assert_not_called()


def test_a_config_error_becomes_a_warning_not_an_exception(tmp_path: Path) -> None:
    with patch("infrafoundry.core.config.ConfigManager") as mocked:
        mocked.return_value.load_environment.side_effect = InfraFoundryError("broken")
        lines = provider(tmp_path).certificate_plan_lines("test")
    assert lines == [("certificate check failed: broken", True)]
