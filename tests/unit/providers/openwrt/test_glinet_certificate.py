"""The GL.iNet certificate installer: order, restore and secrecy (#1687)."""

from __future__ import annotations

import ssl
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from infrafoundry.core.certs.install import CertificateTarget, parse_target
from infrafoundry.core.certs.keys import der_sha256
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.providers.openwrt.glinet.certificate import (
    NGINX_CERT,
    NGINX_CONF,
    NGINX_KEY,
    PREV_SUFFIX,
    GlinetCertificateInstaller,
    served_sha256,
)
from infrafoundry.providers.openwrt.glinet.settings import GlinetWebSettings
from infrafoundry.providers.openwrt.settings import OpenWrtSettings
from tests.unit.core.certs.fakes import TestCa

pytestmark = pytest.mark.unit

NAMES = ["router-a.example.com"]


def _pems() -> tuple[str, str, str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    chain = TestCa().sign(key_pem, NAMES)
    marker = "-----END CERTIFICATE-----\n"
    cert, rest = chain.split(marker, 1)
    cert += marker
    sha = der_sha256(ssl.PEM_cert_to_DER_cert(cert))
    return cert, rest, key_pem, sha


CERT, CHAIN, KEY, SHA = _pems()


class FakeSsh:
    """Stands in for ``SshCertificateInstaller``: records the order of its calls."""

    def __init__(self) -> None:
        self.events: list[str] = []
        self.scripts: list[tuple[str, str]] = []
        self.installs: list[tuple[CertificateTarget, str, str, str]] = []
        self.fail_install: Exception | None = None
        self.fail_script: dict[str, Exception] = {}

    def run_script(self, target: CertificateTarget, script: str, what: str) -> None:
        self.events.append(f"script:{what}")
        self.scripts.append((what, script))
        error = self.fail_script.get(what)
        if error:
            raise error

    def install(self, target: CertificateTarget, cert: str, chain: str, key: str) -> None:
        self.events.append("install")
        self.installs.append((target, cert, chain, key))
        if self.fail_install:
            raise self.fail_install


class Rig:
    def __init__(self, *, validates: bool = True) -> None:
        self.ssh = FakeSsh()
        self.verified: list[tuple[CertificateTarget, str]] = []
        self.verify_error: Exception | None = None
        self.validated: list[tuple[str, int, str]] = []
        self.chain_validates = validates
        self.probed: list[GlinetWebSettings] = []
        self.probe_error: Exception | None = None

    def verify(self, target: CertificateTarget, sha: str) -> None:
        self.ssh.events.append("verify")
        self.verified.append((target, sha))
        if self.verify_error:
            raise self.verify_error

    def validates(self, address: str, port: int, name: str) -> bool:
        self.validated.append((address, port, name))
        return self.chain_validates

    def client(self, settings: GlinetWebSettings) -> Any:
        rig = self

        class Probe:
            def probe_tls(self) -> None:
                rig.ssh.events.append("probe")
                rig.probed.append(settings)
                if rig.probe_error:
                    raise rig.probe_error

        return Probe()

    def installer(self, web_port: int = 443) -> GlinetCertificateInstaller:
        return GlinetCertificateInstaller(
            OpenWrtSettings(address="192.0.2.2", ssh_user="root", ssh_port=22),
            web_port,
            ssh=self.ssh,  # type: ignore[arg-type]
            verify=self.verify,
            validates=self.validates,
            client_factory=self.client,
        )


def target(**raw: Any) -> CertificateTarget:
    return parse_target({"provider": "openwrt", **raw}, NAMES)


def run(rig: Rig, tgt: CertificateTarget | None = None, web_port: int = 443) -> None:
    rig.installer(web_port).install(tgt or target(), CERT, CHAIN, KEY)


BACKUP = "backing up the current certificate"
RESTORE = "restoring the previous certificate"
REMOVE = "removing the backup of the previous certificate"


def test_the_steps_run_in_order_and_the_backup_is_removed() -> None:
    rig = Rig()
    run(rig)
    assert rig.ssh.events == [
        f"script:{BACKUP}",
        "install",
        "verify",
        "probe",
        f"script:{REMOVE}",
    ]


def test_the_core_install_gets_the_fixed_parameters() -> None:
    rig = Rig()
    run(rig)
    tgt, cert, chain, key = rig.ssh.installs[0]
    assert (cert, chain, key) == (CERT, CHAIN, KEY)
    assert tgt.fullchain_path == NGINX_CERT
    assert tgt.cert_path is None
    assert tgt.key_path == NGINX_KEY
    assert (tgt.owner, tgt.group, tgt.cert_mode, tgt.key_mode) == ("root", "root", "0644", "0600")
    assert tgt.sudo is False
    assert tgt.reload == ("sh", "-c", "nginx -t && nginx -s reload")
    endpoint = tgt.endpoint
    assert endpoint is not None
    assert (endpoint.address, endpoint.port, endpoint.user) == ("192.0.2.2", 22, "root")


def test_a_recorded_host_key_pins_the_ssh_endpoint() -> None:
    key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSentinelPublicKey0"
    rig = Rig()
    installer = GlinetCertificateInstaller(
        OpenWrtSettings(address="192.0.2.2", ssh_host_key=key),
        443,
        ssh=rig.ssh,  # type: ignore[arg-type]
        verify=rig.verify,
        validates=rig.validates,
        client_factory=rig.client,
    )
    installer.install(target(), CERT, CHAIN, KEY)
    endpoint = rig.ssh.installs[0][0].endpoint
    assert endpoint is not None
    assert endpoint.known_hosts == (f"192.0.2.2 {key}",)
    assert endpoint.host_key_alias == "192.0.2.2"


def test_no_recorded_host_key_leaves_the_endpoint_unpinned() -> None:
    rig = Rig()
    run(rig)
    endpoint = rig.ssh.installs[0][0].endpoint
    assert endpoint is not None
    assert endpoint.known_hosts == () and endpoint.host_key_alias is None


def test_the_backup_script_refuses_other_firmware_and_copies_both_files() -> None:
    rig = Rig()
    run(rig)
    script = rig.ssh.scripts[0][1]
    assert NGINX_CONF in script
    assert "exit 20" in script
    assert "umask 077" in script
    assert f"cp -p {NGINX_CERT} {NGINX_CERT}{PREV_SUFFIX}" in script
    assert f"cp -p {NGINX_KEY} {NGINX_KEY}{PREV_SUFFIX}" in script


def test_a_refused_backup_stops_before_any_install() -> None:
    rig = Rig()
    rig.ssh.fail_script[BACKUP] = CertificateInstallError("not a GL.iNet firmware")
    with pytest.raises(CertificateInstallError, match=r"not a GL\.iNet firmware"):
        run(rig)
    assert rig.ssh.installs == []


def test_a_failed_install_removes_the_backup_without_restoring() -> None:
    rig = Rig()
    rig.ssh.fail_install = CertificateInstallError(
        "the reload on 'router-a' failed; the previous certificate was restored"
    )
    with pytest.raises(CertificateInstallError, match="previous certificate was restored"):
        run(rig)
    assert rig.ssh.events == [f"script:{BACKUP}", "install", f"script:{REMOVE}"]
    assert rig.verified == []


def test_the_served_certificate_is_checked_on_the_web_port_by_default() -> None:
    rig = Rig()
    run(rig, web_port=8443)
    verified, sha = rig.verified[0]
    assert sha == SHA
    assert (verified.verify_port, verified.verify_server_name) == (8443, "router-a.example.com")
    assert verified.endpoint is not None and verified.endpoint.address == "192.0.2.2"
    assert rig.validated == [("192.0.2.2", 8443, "router-a.example.com")]


def test_an_explicit_verify_port_wins_for_the_check() -> None:
    rig = Rig()
    run(rig, target(verify={"port": 9443}), web_port=8443)
    assert rig.verified[0][0].verify_port == 9443
    assert rig.validated[0][1] == 9443
    assert rig.probed[0].port == 8443


def test_a_production_chain_must_validate_in_the_rpc_client() -> None:
    rig = Rig()
    run(rig)
    web = rig.probed[0]
    assert (web.address, web.port, web.tls_server_name) == ("192.0.2.2", 443, NAMES[0])
    assert web.password == ""


def test_a_staging_chain_is_only_checked_by_its_hash() -> None:
    rig = Rig(validates=False)
    run(rig)
    assert rig.probed == []
    assert rig.ssh.events[-1] == f"script:{REMOVE}"


@pytest.mark.parametrize("stage", ["verify", "probe"])
def test_a_failed_check_restores_the_previous_certificate(stage: str) -> None:
    rig = Rig()
    if stage == "verify":
        rig.verify_error = CertificateInstallError("verification of 'router-a' failed")
    else:
        rig.probe_error = OSError("does not validate")
    with pytest.raises(CertificateInstallError, match="the previous certificate was restored"):
        run(rig)
    assert rig.ssh.events[-1] == f"script:{RESTORE}"
    script = dict(rig.ssh.scripts)[RESTORE]
    assert f"mv -f {NGINX_CERT}{PREV_SUFFIX} {NGINX_CERT}" in script
    assert f"mv -f {NGINX_KEY}{PREV_SUFFIX} {NGINX_KEY}" in script
    assert script.endswith("nginx -t && nginx -s reload")
    assert REMOVE not in dict(rig.ssh.scripts)


def test_a_failed_restore_names_the_files_left_on_the_router() -> None:
    rig = Rig()
    rig.verify_error = CertificateInstallError("verification of 'router-a' failed")
    rig.ssh.fail_script[RESTORE] = CertificateInstallError("restoring failed (exit 1)")
    with pytest.raises(CertificateInstallError) as raised:
        run(rig)
    message = str(raised.value)
    assert f"{NGINX_CERT}{PREV_SUFFIX}" in message
    assert f"{NGINX_KEY}{PREV_SUFFIX}" in message
    assert "verification of 'router-a' failed" in message


def test_a_failed_backup_removal_is_only_logged(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig()
    rig.ssh.fail_script[REMOVE] = CertificateInstallError("cleaning failed")
    run(rig)
    assert "could not remove" in caplog.text


def test_no_pem_text_or_key_line_reaches_an_error() -> None:
    rig = Rig()
    leak = f"boom\n{KEY}\n{CERT}\nlast line"
    rig.ssh.fail_install = CertificateInstallError(leak)
    with pytest.raises(CertificateInstallError) as raised:
        run(rig)
    message = str(raised.value)
    assert "PRIVATE" not in message
    assert "BEGIN" not in message
    for line in KEY.splitlines()[1:-1]:
        assert line not in message
    assert "boom" in message


def test_a_non_install_error_is_wrapped_without_secrets() -> None:
    rig = Rig()
    rig.verify_error = OSError(f"x {KEY}")
    with pytest.raises(CertificateInstallError) as raised:
        run(rig)
    assert "PRIVATE" not in str(raised.value)


def test_an_unreadable_certificate_is_an_install_error() -> None:
    rig = Rig()
    with pytest.raises(CertificateInstallError):
        rig.installer().install(target(), "not a certificate", "", KEY)
    assert rig.ssh.events == []


def test_served_sha256_hashes_what_the_router_serves() -> None:
    calls: list[tuple[str, int, str]] = []

    def fetch(address: str, port: int, name: str) -> bytes:
        calls.append((address, port, name))
        return b"der"

    assert served_sha256("192.0.2.2", 443, "router-a.example.com", fetch) == der_sha256(b"der")
    assert calls == [("192.0.2.2", 443, "router-a.example.com")]
