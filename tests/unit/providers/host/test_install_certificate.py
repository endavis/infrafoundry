"""``HostProvider.install_certificate``: the optional install hook (#1682)."""

from __future__ import annotations

import pytest

from infrafoundry.core.certs.install import (
    CertificateSchemaError,
    CertificateTarget,
    TargetEndpoint,
    resolve_target,
)
from infrafoundry.core.certs.keys import der_sha256
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.core.certs.ssh_installer import SshCertificateInstaller
from infrafoundry.core.protocols import ChecksServedCertificate, InstallsCertificate
from infrafoundry.providers.host import HostProvider
from tests.unit.core.certs.fakes import FakeRun, certificate_resource, host_resource

pytestmark = pytest.mark.unit

KEY = "-----BEGIN " + "PRIVATE KEY-----\nSENTINEL-NOT-A-REAL-KEY\n-----END " + "PRIVATE KEY-----\n"


def resolved() -> object:
    return resolve_target(
        certificate_resource().config["target"], ["example.com"], [host_resource()]
    )


def test_the_host_provider_implements_the_protocol(provider: HostProvider) -> None:
    assert isinstance(provider, InstallsCertificate)


def test_install_goes_through_the_ssh_installer(provider: HostProvider) -> None:
    run = FakeRun()
    provider._certificate_installer = SshCertificateInstaller(run)
    provider.install_certificate(resolved(), "CERT\n", "CHAIN\n", KEY)  # type: ignore[arg-type]
    assert run.calls[0][1]["input"] == "CERT\nCHAIN\n"
    assert run.calls[1][1]["input"] == KEY
    assert all("SENTINEL" not in " ".join(argv) for argv, _ in run.calls)


def test_a_failure_surfaces_as_a_certificate_install_error(provider: HostProvider) -> None:
    provider._certificate_installer = SshCertificateInstaller(FakeRun(returncode=255))
    with pytest.raises(CertificateInstallError, match="failed"):
        provider.install_certificate(resolved(), "C", "", KEY)  # type: ignore[arg-type]


def served_target(jumphost: str | None = None, verify: bool = True) -> CertificateTarget:
    return CertificateTarget(
        provider="host",
        resource="proxy-01",
        key_path="/etc/ssl/private/key.pem",
        endpoint=TargetEndpoint(address="192.0.2.10", jumphost=jumphost),
        verify_port=443 if verify else None,
        verify_server_name="proxy.example.com" if verify else None,
    )


DER = b"served-der"


def test_the_host_provider_checks_the_served_certificate(provider: HostProvider) -> None:
    assert isinstance(provider, ChecksServedCertificate)


def test_a_matching_served_certificate_is_true(provider: HostProvider) -> None:
    calls: list[tuple[str, int, str]] = []

    def fetch(address: str, port: int, name: str) -> bytes:
        calls.append((address, port, name))
        return DER

    provider._fetch = fetch
    assert provider.serves_certificate(served_target(), der_sha256(DER)) is True
    assert calls == [("192.0.2.10", 443, "proxy.example.com")]


def test_another_served_certificate_is_false(provider: HostProvider) -> None:
    provider._fetch = lambda *_: b"self-signed"
    assert provider.serves_certificate(served_target(), der_sha256(DER)) is False


def test_a_target_without_verify_has_nothing_to_probe(provider: HostProvider) -> None:
    def boom(*_: object) -> bytes:
        raise AssertionError("must not fetch")

    provider._fetch = boom
    assert provider.serves_certificate(served_target(verify=False), "x") is True


def test_a_jumphost_target_fetches_through_the_jump_host(provider: HostProvider) -> None:
    seen: list[tuple[str, str, int, str]] = []

    def jump(jumphost: str, address: str, port: int, name: str) -> bytes:
        seen.append((jumphost, address, port, name))
        return DER

    def direct(*_: object) -> bytes:
        raise AssertionError("must use the jump host")

    provider._fetch = direct
    provider._jump_fetch = jump
    target = served_target(jumphost="jump.example.com")
    assert provider.serves_certificate(target, der_sha256(DER)) is True
    assert seen == [("jump.example.com", "192.0.2.10", 443, "proxy.example.com")]


def test_a_refused_connection_means_not_served(provider: HostProvider) -> None:
    def refused(*_: object) -> bytes:
        raise ConnectionRefusedError("refused")

    provider._fetch = refused
    provider._jump_fetch = refused
    assert provider.serves_certificate(served_target(), "x") is False
    target = served_target(jumphost="jump.example.com")
    assert provider.serves_certificate(target, "x") is False


def test_an_unreachable_host_raises_os_error(provider: HostProvider) -> None:
    def down(*_: object) -> bytes:
        raise TimeoutError("down")

    provider._fetch = down
    with pytest.raises(OSError):
        provider.serves_certificate(served_target(), "x")


def test_a_local_host_cannot_be_a_certificate_target() -> None:
    local = host_resource(connection="local")
    local.config.pop("address")
    with pytest.raises(CertificateSchemaError, match="connection: local"):
        resolve_target(certificate_resource().config["target"], ["example.com"], [local])
