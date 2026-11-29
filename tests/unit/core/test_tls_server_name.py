"""The fixed-server-name adapter shared by the API certificate installers."""

from __future__ import annotations

import datetime as dt
import socket
import ssl
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from infrafoundry.core.tls_server_name import ServerNameAdapter, ServerNameHTTPSConnection

pytestmark = pytest.mark.unit


def test_the_adapter_pins_sni_and_the_host_name_check() -> None:
    adapter = ServerNameAdapter("device.example.com")
    kwargs = adapter.poolmanager.connection_pool_kw
    assert kwargs["server_hostname"] == "device.example.com"
    assert kwargs["assert_hostname"] == "device.example.com"


def test_the_longest_mount_prefix_selects_the_adapter() -> None:
    session = requests.Session()
    session.mount("https://192.0.2.1", ServerNameAdapter("device.example.com"))
    adapter = session.get_adapter("https://192.0.2.1/api/cluster")
    assert isinstance(adapter, ServerNameAdapter)
    assert not isinstance(session.get_adapter("https://192.0.2.9/api"), ServerNameAdapter)


# -- ServerNameHTTPSConnection (#1687) ---------------------------------------------------


@dataclass
class TlsServer:
    port: int
    ca_pem: str


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _sign(
    subject: str,
    key: ec.EllipticCurvePrivateKey,
    issuer: x509.Name,
    signer: ec.EllipticCurvePrivateKey,
    *,
    ca: bool,
    san: str | None = None,
) -> x509.Certificate:
    now = dt.datetime.now(dt.UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(subject))
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    builder = builder.add_extension(
        x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
    ).add_extension(
        x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False
    )
    if ca:
        builder = builder.add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
    if san:
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.DNSName(san)]), critical=False
        )
    return builder.sign(signer, hashes.SHA256())


@pytest.fixture
def tls_server(tmp_path: Path) -> Iterator[TlsServer]:
    """A TLS server on 127.0.0.1 whose certificate is signed by a throw-away CA."""
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = _sign("Test CA", ca_key, _name("Test CA"), ca_key, ca=True)
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf = _sign(
        "router-a.example.com", leaf_key, ca.subject, ca_key, ca=False, san="router-a.example.com"
    )
    cert_file, key_file = tmp_path / "leaf.pem", tmp_path / "leaf.key"
    cert_file.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        leaf_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert_file), str(key_file))
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            try:
                with context.wrap_socket(conn, server_side=True):
                    pass
            except (OSError, ssl.SSLError):
                conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield TlsServer(listener.getsockname()[1], ca.public_bytes(serialization.Encoding.PEM).decode())
    stop.set()
    listener.close()


def _trusting(server: TlsServer) -> ssl.SSLContext:
    context = ssl.create_default_context(cadata=server.ca_pem)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def test_the_connection_validates_the_chain_and_the_fixed_name(tls_server: TlsServer) -> None:
    conn = ServerNameHTTPSConnection(
        "127.0.0.1",
        tls_server.port,
        server_name="router-a.example.com",
        timeout=5,
        context=_trusting(tls_server),
    )
    conn.connect()
    try:
        assert isinstance(conn.sock, ssl.SSLSocket)
    finally:
        conn.close()


def test_a_certificate_for_another_name_is_refused(tls_server: TlsServer) -> None:
    conn = ServerNameHTTPSConnection(
        "127.0.0.1",
        tls_server.port,
        server_name="other.example.com",
        timeout=5,
        context=_trusting(tls_server),
    )
    with pytest.raises(ssl.SSLCertVerificationError):
        conn.connect()


def test_an_untrusted_chain_is_refused_by_the_default_context(tls_server: TlsServer) -> None:
    conn = ServerNameHTTPSConnection(
        "127.0.0.1", tls_server.port, server_name="router-a.example.com", timeout=5
    )
    with pytest.raises(ssl.SSLCertVerificationError):
        conn.connect()


def test_the_default_context_requires_tls_1_2() -> None:
    conn = ServerNameHTTPSConnection(
        "192.0.2.1", 443, server_name="router-a.example.com", timeout=1
    )
    context = conn._tls_context
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
