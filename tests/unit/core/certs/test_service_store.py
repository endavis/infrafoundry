"""``CertificateService`` with a secret-backend store: write before install, fail closed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.certs.models import AccountRecord
from infrafoundry.core.certs.service import CertificateService
from infrafoundry.core.events.types import EventType
from infrafoundry.core.generated_secrets import BackendGeneratedStore
from infrafoundry.core.provider import ResourceConfig
from tests.unit.core.certs.test_service import KEY_ARMOUR, Rig, host_resource

from .fakes import NOW, FakeBackend, certificate_resource

pytestmark = pytest.mark.unit


def resources(cert: ResourceConfig) -> list[ResourceConfig]:
    return [host_resource(), cert]


class StoreRig(Rig):
    def __init__(self) -> None:
        super().__init__()
        self.backend = FakeBackend()
        self.emitted: list[tuple[EventType, dict[str, Any]]] = []

    def service(self, providers: dict[str, Any] | None = None) -> CertificateService:
        return CertificateService(
            env="prod",
            envs_dir=Path("/cfg/envs"),
            writer=self.writer,  # type: ignore[arg-type]
            store=BackendGeneratedStore("prod", self.backend, "if/"),
            providers={"host": self.host} if providers is None else providers,
            verify=self._verify,
            record_state=lambda r, c: self.states.append((r, c)),
            now=lambda: NOW,
            emit=lambda event, data: self.emitted.append((event, data)),
        )


def test_the_entry_is_written_to_the_backend_before_the_install() -> None:
    rig = StoreRig()
    order: list[str] = []
    original = rig.backend.write_item

    def write_item(name: str, fields: dict[str, str], **kwargs: Any) -> None:
        if name.endswith("acme-certificate/proxy-cert"):
            order.append(f"write:{fields['installed_sha256'] != ''}")
        original(name, fields, **kwargs)

    rig.backend.write_item = write_item  # type: ignore[method-assign]
    outcomes = rig.issue(resources(certificate_resource("proxy-cert")))
    assert [o.action for o in outcomes] == ["issued"]
    # first write before install (not installed), second after (installed)
    assert order == ["write:False", "write:True"]
    assert rig.host.events[0] == "install"
    assert "if/prod/acme-certificate/proxy-cert" in rig.backend.items
    assert rig.writer.history == []
    key = rig.backend.items["if/prod/acme-certificate/proxy-cert"]["key_pem"]
    assert key and KEY_ARMOUR in key


def test_the_account_is_written_once_and_reused() -> None:
    rig = StoreRig()
    rig.issue(resources(certificate_resource("proxy-cert")))
    assert "if/prod/acme-account/staging" in rig.backend.items
    assert rig.writer.history == []
    account_writes = [w for w in rig.backend.writes if w[0].endswith("acme-account/staging")]
    assert len(account_writes) == 1
    rig.acme.calls.clear()
    stored = rig.backend.items["if/prod/acme-account/staging"]
    rig.issue(
        resources(certificate_resource("other-cert", names=("other.example.com",))),
        account=AccountRecord(str(stored["key_pem"]), rig.acme.account_uri),
    )
    assert len([w for w in rig.backend.writes if "acme-account" in w[0]]) == 1


def test_a_failed_write_means_no_install_and_a_failed_event_without_the_pem() -> None:
    rig = StoreRig()
    rig.backend.error = RuntimeError("bw create failed (exit 1)")
    outcomes = rig.issue(resources(certificate_resource("proxy-cert")))
    assert [o.action for o in outcomes] == ["failed"]
    assert rig.host.installed == []
    assert "install" not in rig.host.events
    assert KEY_ARMOUR not in outcomes[0].message
    assert "PRIVATE" not in outcomes[0].message


def test_a_failed_certificate_write_emits_certificate_failed() -> None:
    rig = StoreRig()
    rig.backend.error = RuntimeError("bw create failed (exit 1)")
    emitted: list[EventType] = []
    service = rig.service()
    service._emitter = lambda event, data: emitted.append(event)
    service.issue(
        resources(certificate_resource("proxy-cert")),
        rig.issuer,
        None,
        directory="d",
        directory_id="staging",
    )
    assert emitted == [EventType.CERTIFICATE_FAILED]
