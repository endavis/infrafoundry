"""``certs issue`` and ``renew`` reinstall a certificate the device no longer serves (#1687)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from tests.unit.cli.test_certs import Harness
from tests.unit.cli.test_certs_renew import with_stored

pytestmark = pytest.mark.unit


def checking(h: Harness, *, served: bool) -> MagicMock:
    check = MagicMock(return_value=served)
    h.host.serves_certificate = check  # type: ignore[attr-defined]
    return check


def test_renew_installs_again_when_the_device_serves_another_certificate() -> None:
    h = Harness()
    with_stored(h)
    check = checking(h, served=False)
    result = h.run("renew", "--env", "dev")
    assert result.exit_code == 0, result.output
    assert "installed  proxy-cert" in result.output
    assert len(h.host.installed) == 1
    assert h.acme.calls == []  # no new order
    check.assert_called_once()
    assert check.call_args.args[0].env == "dev"
    assert h.events == ["lock:0:900", "verify", "unlock"]


def test_renew_stays_silent_when_the_device_serves_the_installed_certificate() -> None:
    h = Harness()
    with_stored(h)
    check = checking(h, served=True)
    result = h.run("renew", "--env", "dev")
    assert result.exit_code == 0 and result.output == ""
    check.assert_called_once()
    assert h.events == [] and h.host.installed == []


def test_renew_dry_run_never_contacts_the_device() -> None:
    h = Harness()
    with_stored(h)
    check = checking(h, served=False)
    result = h.run("renew", "--env", "dev", "--dry-run")
    assert result.exit_code == 0 and "Nothing is due." in result.output
    check.assert_not_called()
    assert h.events == []


def test_status_never_contacts_the_device() -> None:
    h = Harness()
    with_stored(h)
    check = checking(h, served=False)
    assert h.run("status", "--env", "dev").exit_code == 0
    check.assert_not_called()


def test_renew_with_an_unknown_name_is_still_a_usage_error() -> None:
    h = Harness()
    checking(h, served=False)
    assert h.run("renew", "--env", "dev", "nope").exit_code == 2


def test_issue_installs_a_replaced_certificate_without_a_new_order() -> None:
    h = Harness()
    with_stored(h)
    check = checking(h, served=False)
    result = h.run("issue", "--env", "dev")
    assert result.exit_code == 0, result.output
    assert "installed  proxy-cert" in result.output
    assert len(h.host.installed) == 1
    assert h.acme.calls == []
    check.assert_called_once()


def test_issue_with_a_matching_certificate_does_nothing() -> None:
    h = Harness()
    with_stored(h)
    checking(h, served=True)
    result = h.run("issue", "--env", "dev")
    assert result.exit_code == 0
    assert "skipped    proxy-cert" in result.output
    assert h.host.installed == []


def test_issue_with_an_unknown_name_is_a_usage_error() -> None:
    h = Harness()
    checking(h, served=False)
    assert h.run("issue", "--env", "dev", "nope").exit_code == 2
