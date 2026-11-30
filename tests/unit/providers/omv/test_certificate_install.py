"""Tests for the OpenMediaVault certificate installer."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

import pytest

from infrafoundry.core.certs.install import CertificateTarget
from infrafoundry.core.certs.keys import describe
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.providers.omv.client import OmvConnectionError, OmvRpc, OmvRpcError
from infrafoundry.providers.omv.components.certificate import (
    COMMENT,
    NEW_OBJECT_UUID,
    OmvCertificateInstaller,
)
from infrafoundry.providers.omv.settings import OmvSettings
from tests.unit.providers.mikrotik.certificate_fake import make_cert
from tests.unit.providers.omv.rpc_fake import FakeOmv

pytestmark = pytest.mark.unit

PASSWORD = "pw-example-0123"
SETTINGS = OmvSettings("http://192.0.2.10", "admin", PASSWORD, apply_timeout=77)
TARGET = CertificateTarget(
    provider="omv",
    resource="omv",
    key_path="",
    verify_server_name="nas-a.example.com",
    env="test",
)
CHAIN = "-----BEGIN CERTIFICATE-----\nQ0hBSU4=\n-----END CERTIFICATE-----\n"


class Harness:
    """An installer wired to a fake NAS, recording the verify and validates calls."""

    def __init__(self, fake: FakeOmv, *, validates: bool = True) -> None:
        self.fake = fake
        self.verified: list[tuple[CertificateTarget, str]] = []
        self.validating = FakeOmv()
        self.factory_settings: list[OmvSettings] = []
        self.verify_error: CertificateInstallError | None = None
        self._validates = validates
        self.installer = OmvCertificateInstaller(
            SETTINGS,
            fake,
            client_factory=self._factory,
            verify=self._verify,
            validates=lambda address, port, name: self._validates,
        )

    def _factory(self, settings: OmvSettings) -> OmvRpc:
        self.factory_settings.append(settings)
        # the validating client talks to the same NAS
        self.validating.certs = self.fake.certs
        self.validating.webgui = self.fake.webgui
        return self.validating

    def _verify(self, target: CertificateTarget, sha: str) -> None:
        self.verified.append((target, sha))
        if self.verify_error is not None:
            raise self.verify_error


def _install(harness: Harness, cert: str, key: str, chain: str = CHAIN, **kw: Any) -> None:
    harness.installer.install(replace(TARGET, **kw), cert, chain, key)


def test_a_first_install_creates_the_marker_object_and_switches_the_web_ui() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    harness = Harness(fake)

    _install(harness, cert, key)

    assert fake.names() == [
        "CertificateMgmt.getList",
        "WebGui.getSettings",
        "CertificateMgmt.set",
        "WebGui.setSettings",
        "Config.applyChanges",
    ]
    (create,) = fake.params("CertificateMgmt.set")
    assert create["uuid"] == NEW_OBJECT_UUID and create["comment"] == COMMENT
    assert create["certificate"] == cert.strip() + "\n" + CHAIN.strip() + "\n"
    assert create["privatekey"] == key
    assert fake.webgui == {
        "port": 80,
        "enablessl": True,
        "sslport": 443,
        "forcesslonly": False,
        "sslcertificateref": "uuid-1",
        "timeout": 5,
    }
    assert fake.params("Config.applyChanges") == [{"modules": [], "force": False}]
    assert fake.calls[-1][3] == 77
    assert (fake.logins, fake.logouts) == (1, 1)


def test_force_ssl_only_is_sent_and_other_web_ui_values_are_kept() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.webgui.update(port=8080, timeout=30)
    _install(Harness(fake), cert, key, force_ssl_only=True)
    assert fake.webgui["forcesslonly"] is True
    assert (fake.webgui["port"], fake.webgui["timeout"]) == (8080, 30)


def test_an_empty_chain_sends_only_the_leaf() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    _install(Harness(fake), cert, key, chain="")
    assert fake.params("CertificateMgmt.set")[0]["certificate"] == cert.strip() + "\n"


def test_a_first_install_deletes_nothing() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    _install(Harness(fake), cert, key)
    assert "CertificateMgmt.delete" not in fake.names()
    assert fake.names().count("Config.applyChanges") == 1


def test_a_renewal_creates_a_new_object_and_deletes_the_old_one() -> None:
    first, key1 = make_cert("nas-a.example.com")
    second, key2 = make_cert("nas-a.example.com")
    fake = FakeOmv()
    harness = Harness(fake, validates=False)
    _install(harness, first, key1)
    fake.calls.clear()
    _install(harness, second, key2)

    assert [c["uuid"] for c in fake.certs] == ["uuid-2"]
    assert fake.certs[0]["certificate"].startswith(second.strip())
    assert fake.webgui["sslcertificateref"] == "uuid-2"
    assert fake.params("CertificateMgmt.set")[0]["uuid"] == NEW_OBJECT_UUID
    assert fake.params("CertificateMgmt.delete") == [{"uuid": "uuid-1"}]
    names = fake.names()
    assert names.index("WebGui.setSettings") < names.index("CertificateMgmt.delete")
    assert names[-2:] == ["CertificateMgmt.delete", "Config.applyChanges"]
    assert names.count("Config.applyChanges") == 2


def test_unmarked_certificates_are_never_deleted() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.certs.append({"uuid": "manual-1", "comment": "my own", "certificate": "X"})
    fake.certs.append({"uuid": "manual-2", "comment": f"{COMMENT}-not", "certificate": "Y"})
    _install(Harness(fake), cert, key)

    assert fake.certs[0] == {"uuid": "manual-1", "comment": "my own", "certificate": "X"}
    assert fake.certs[1]["certificate"] == "Y"
    assert "CertificateMgmt.delete" not in fake.names()
    assert len(fake.certs) == 3


def test_two_previous_marker_rows_are_both_deleted() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.certs += [{"uuid": "a", "comment": COMMENT}, {"uuid": "b", "comment": COMMENT}]
    _install(Harness(fake, validates=False), cert, key)
    assert fake.params("CertificateMgmt.delete") == [{"uuid": "a"}, {"uuid": "b"}]
    assert [c["uuid"] for c in fake.certs] == ["uuid-1"]


def test_a_failed_served_check_deletes_nothing_and_names_the_new_uuid() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.certs.append({"uuid": "old-1", "comment": COMMENT})
    fake.webgui.update(sslcertificateref="old-1")
    harness = Harness(fake)
    harness.verify_error = CertificateInstallError("it serves a different certificate")
    with pytest.raises(CertificateInstallError) as caught:
        _install(harness, cert, key)
    assert "CertificateMgmt.delete" not in fake.names()
    assert {c["uuid"] for c in fake.certs} == {"old-1", "uuid-1"}
    assert "uuid-1" in str(caught.value) and "sslcertificateref='old-1'" in str(caught.value)


def test_a_failed_delete_only_warns(caplog: pytest.LogCaptureFixture) -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.certs.append({"uuid": "old-1", "comment": COMMENT})
    fake.errors[("CertificateMgmt", "delete")] = OmvRpcError("CertificateMgmt.delete failed: no")
    with caplog.at_level(logging.WARNING):
        _install(Harness(fake, validates=False), cert, key)
    assert "old-1" in caplog.text
    assert fake.webgui["sslcertificateref"] == "uuid-1"


def test_the_fake_refuses_to_delete_a_referenced_object() -> None:
    fake = FakeOmv()
    fake.certs.append({"uuid": "in-use", "comment": COMMENT})
    fake.webgui["sslcertificateref"] = "in-use"
    with pytest.raises(OmvRpcError, match="still referenced"):
        fake.call("CertificateMgmt", "delete", {"uuid": "in-use"})


def test_the_cleanup_uses_the_validating_client_for_a_production_chain() -> None:
    cert, key = make_cert("nas-a.example.com")
    harness = Harness(FakeOmv())
    harness.fake.certs.append({"uuid": "old-1", "comment": COMMENT})
    _install(harness, cert, key)
    assert harness.validating.names() == [
        "WebGui.getSettings",
        "CertificateMgmt.delete",
        "Config.applyChanges",
    ]


def test_an_sslport_mismatch_fails_before_any_write() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv(sslport=8443)
    with pytest.raises(CertificateInstallError, match="https_port"):
        _install(Harness(fake), cert, key)
    assert fake.names() == ["CertificateMgmt.getList", "WebGui.getSettings"]


def test_the_served_check_uses_the_host_port_and_name() -> None:
    cert, key = make_cert("nas-a.example.com")
    harness = Harness(FakeOmv())
    _install(harness, cert, key)
    ((target, sha),) = harness.verified
    assert sha == describe(cert).sha256
    assert target.endpoint is not None and target.endpoint.address == "192.0.2.10"
    assert (target.verify_port, target.verify_server_name) == (443, "nas-a.example.com")


def test_an_explicit_verify_port_wins() -> None:
    cert, key = make_cert("nas-a.example.com")
    harness = Harness(FakeOmv())
    _install(harness, cert, key, verify_port=8443)
    assert harness.verified[0][0].verify_port == 8443
    assert harness.factory_settings[0].https_port == 8443


def test_a_connection_drop_on_apply_still_verifies(caplog: pytest.LogCaptureFixture) -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.errors[("Config", "applyChanges")] = OmvConnectionError("dropped")
    harness = Harness(fake)
    with caplog.at_level(logging.INFO):
        _install(harness, cert, key)
    assert len(harness.verified) == 1
    assert "web server restarted while applying" in caplog.text


def test_the_validating_client_logs_in_over_a_validated_session() -> None:
    cert, key = make_cert("nas-a.example.com")
    harness = Harness(FakeOmv())
    _install(harness, cert, key)

    (settings,) = harness.factory_settings
    assert settings.tls_server_name == "nas-a.example.com"
    assert harness.validating.names() == ["WebGui.getSettings"]
    assert (harness.validating.logins, harness.validating.logouts) == (1, 1)


def test_a_staging_certificate_skips_the_validating_client() -> None:
    cert, key = make_cert("nas-a.example.com")
    harness = Harness(FakeOmv(), validates=False)
    _install(harness, cert, key)
    assert harness.factory_settings == []


def test_a_failing_validating_client_raises() -> None:
    cert, key = make_cert("nas-a.example.com")
    harness = Harness(FakeOmv())
    harness.validating.login_error = OmvConnectionError("certificate failed validation")
    with pytest.raises(CertificateInstallError, match="validating client failed"):
        _install(harness, cert, key)


def test_a_failed_served_check_names_the_object_and_the_previous_settings() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.webgui.update(sslcertificateref="old-ref")
    harness = Harness(fake)
    harness.verify_error = CertificateInstallError("it serves a different certificate")
    with pytest.raises(CertificateInstallError) as caught:
        _install(harness, cert, key)
    text = str(caught.value)
    assert "uuid-1" in text and "enablessl=False" in text and "sslcertificateref='old-ref'" in text
    assert "System > Workbench" in text


def test_a_failure_before_apply_mentions_the_pending_changes() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.errors[("WebGui", "setSettings")] = OmvRpcError("WebGui.setSettings failed: no")
    with pytest.raises(CertificateInstallError, match="pending-changes banner"):
        _install(Harness(fake), cert, key)
    assert "Config.applyChanges" not in fake.names()
    assert fake.logouts == 1


def test_an_rpc_error_that_echoes_pem_is_scrubbed() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    key_line = key.splitlines()[1]
    leaked = f"bad key\n{key}\nline {key_line} {PASSWORD}"
    fake.errors[("CertificateMgmt", "set")] = OmvRpcError(leaked)
    with pytest.raises(CertificateInstallError) as caught:
        _install(Harness(fake), cert, key)
    text = str(caught.value)
    assert "PRIVATE" not in text and key_line not in text and PASSWORD not in text


def test_no_message_or_log_holds_the_key_or_the_password(caplog: pytest.LogCaptureFixture) -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.errors[("Config", "applyChanges")] = OmvConnectionError("dropped")
    with caplog.at_level(logging.DEBUG):
        _install(Harness(fake), cert, key)
    assert PASSWORD not in caplog.text and "PRIVATE" not in caplog.text
    assert key.splitlines()[1] not in caplog.text


def test_a_login_failure_is_an_install_error() -> None:
    cert, key = make_cert("nas-a.example.com")
    fake = FakeOmv()
    fake.login_error = OmvRpcError("Session.login failed: Incorrect username or password.")
    with pytest.raises(CertificateInstallError, match="Incorrect username or password"):
        _install(Harness(fake), cert, key)
    assert fake.calls == []


def test_an_unreadable_certificate_is_an_install_error() -> None:
    with pytest.raises(CertificateInstallError):
        _install(Harness(FakeOmv()), "not a certificate", "key")


def test_a_missing_server_name_is_an_error() -> None:
    cert, key = make_cert("nas-a.example.com")
    with pytest.raises(CertificateInstallError, match=r"verify\.server_name"):
        _install(Harness(FakeOmv()), cert, key, verify_server_name=None)
