"""Served-certificate checks and install-only retries of a replaced certificate (#1687)."""

from __future__ import annotations

import pytest

from infrafoundry.core.certs.install import CertificateTarget
from infrafoundry.core.certs.models import CertificateError, CertificateInstallError
from infrafoundry.core.certs.service import CertificateService

from .fakes import certificate_resource
from .test_service import DIRECTORY, FakeHost, Rig, resources, stored_entry

pytestmark = pytest.mark.unit


class CheckingHost(FakeHost):
    """A provider that can tell what the device serves."""

    def __init__(self, served: bool = True) -> None:
        super().__init__()
        self.served = served
        self.error_on_check: Exception | None = None
        self.checked: list[tuple[CertificateTarget, str]] = []

    def serves_certificate(self, target: CertificateTarget, expected_sha256: str) -> bool:
        self.checked.append((target, expected_sha256))
        if self.error_on_check:
            raise self.error_on_check
        return self.served


def service(rig: Rig, host: object) -> CertificateService:
    return rig.service({"host": host})


def test_a_device_serving_another_certificate_is_a_mismatch() -> None:
    rig = Rig()
    host = CheckingHost(served=False)
    entry = stored_entry(rig)
    res = resources(certificate_resource(stored=entry))
    assert service(rig, host).served_mismatches(res) == {
        "proxy-cert": "the target serves a different certificate"
    }
    target, sha = host.checked[0]
    assert sha == entry["sha256"]
    assert target.env == "prod"


def test_a_device_serving_the_installed_certificate_is_no_mismatch() -> None:
    rig = Rig()
    res = resources(certificate_resource(stored=stored_entry(rig)))
    assert service(rig, CheckingHost()).served_mismatches(res) == {}


def test_providers_without_the_protocol_and_uninstalled_entries_are_skipped() -> None:
    rig = Rig()
    res = resources(certificate_resource(stored=stored_entry(rig)))
    assert service(rig, FakeHost()).served_mismatches(res) == {}
    host = CheckingHost(served=False)
    pending = resources(certificate_resource(stored=stored_entry(rig, installed=False)))
    assert service(rig, host).served_mismatches(pending) == {}
    assert service(rig, host).served_mismatches(resources(certificate_resource())) == {}
    assert host.checked == []


@pytest.mark.parametrize("error", [OSError("down"), CertificateInstallError("settings")])
def test_an_unreachable_device_is_logged_and_skipped(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    rig = Rig()
    host = CheckingHost()
    host.error_on_check = error
    res = resources(certificate_resource(stored=stored_entry(rig)))
    assert service(rig, host).served_mismatches(res) == {}
    assert "could not check what 'proxy-cert' serves" in caplog.text


def test_only_restricts_the_check_and_unknown_names_are_an_error() -> None:
    rig = Rig()
    host = CheckingHost(served=False)
    res = resources(
        certificate_resource("a", stored=stored_entry(rig)),
        certificate_resource("b", stored=stored_entry(rig)),
    )
    assert set(service(rig, host).served_mismatches(res, only=["b"])) == {"b"}
    with pytest.raises(CertificateError):
        service(rig, host).served_mismatches(res, only=["nope"])


def test_plan_lists_a_reinstall_for_an_otherwise_current_certificate() -> None:
    rig = Rig()
    res = resources(certificate_resource(stored=stored_entry(rig)))
    svc = service(rig, CheckingHost())
    assert svc.plan(res, directory=DIRECTORY) == []
    plans = svc.plan(res, directory=DIRECTORY, reinstall={"proxy-cert": "it serves another"})
    assert [(p.name, p.action, p.reason) for p in plans] == [
        ("proxy-cert", "install", "it serves another")
    ]


def test_a_reinstall_installs_without_a_new_order_and_records_the_install() -> None:
    rig = Rig()
    host = CheckingHost()
    entry = stored_entry(rig)
    res = resources(certificate_resource(stored=entry))
    outcomes = service(rig, host).renew(
        res, rig.issuer, None, directory=DIRECTORY, directory_id="staging",
        reinstall={"proxy-cert": "x"},
    )  # fmt: skip
    assert [o.action for o in outcomes] == ["installed"]
    assert rig.acme.orders == []
    assert host.installed[0][3] == entry["key_pem"]
    assert rig.writer.history[-1][1]["installed_sha256"] == entry["sha256"]


def test_issue_passes_a_reinstall_on_and_a_failure_stays_retryable() -> None:
    rig = Rig()
    rig.host.error = CertificateInstallError("the reload failed")
    res = resources(certificate_resource(stored=stored_entry(rig)))
    outcomes = rig.issue(res, reinstall={"proxy-cert": "x"})
    assert [o.action for o in outcomes] == ["failed"]
    assert rig.acme.orders == []


def test_the_state_row_target_carries_the_device() -> None:
    rig = Rig()
    cert = certificate_resource(
        names=["router-a.example.com"], stored=stored_entry(rig, installed=False)
    )
    cert.config["target"] = {"provider": "openwrt", "device": "router-a"}
    rig.issue(resources(cert), providers={"openwrt": rig.host})
    assert rig.states[-1][1]["target"]["device"] == "router-a"
