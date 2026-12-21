"""A write OPNsense rejects must raise, not pass silently (#2010).

OPNsense answers a write that fails model validation with HTTP 200 and
``{"result": "failed", "validations": {...}}``, so the HTTP layer sees no
error. Every write method of the VLAN, alias, cron, unbound and Kea services
must turn that body into an ``APIError`` carrying the validation details.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.opnsense.services import (
    alias,
    cron_jobs,
    unbound_forward,
    unbound_host_alias,
    unbound_host_override,
    vlan,
)
from infrafoundry.providers.opnsense.services.base import raise_on_failed_write
from infrafoundry.providers.opnsense.services.kea_dhcp import KeaDHCPService
from tests.helpers.mocks import opnsense_client_mock

_DETAIL = "rejected-by-model-validation"
_FAILED: dict[str, Any] = {"result": "failed", "validations": {"field": _DETAIL}}

Call = Callable[[MagicMock], Any]


def _client() -> Any:
    client = opnsense_client_mock()
    client.request.return_value = dict(_FAILED)
    return client


_VLAN = vlan.VlanConfig(name="v", device="igb0", tag=10, description="d", priority=0)
_VLAN_LIVE = vlan.LiveVlan(uuid="u1", device="igb0", tag=10, description="d", priority=0)
_ALIAS = alias.AliasConfig(name="a", type="host")
_CRON = cron_jobs.CronJobConfig(name="j", command="run")
_FWD = unbound_forward.UnboundForwardConfig(name="f", server="192.0.2.1")
_HOST_ALIAS = unbound_host_alias.UnboundHostAliasConfig(
    name="h", host_name="o", hostname="www", domain="example.com", host_uuid="hu"
)
_OVERRIDE = unbound_host_override.UnboundHostOverrideConfig(
    name="o", hostname="host", domain="example.com"
)

_CASES: dict[str, Call] = {
    "vlan.add": lambda c: vlan.VlanService(c).add(_VLAN),
    "vlan.update": lambda c: vlan.VlanService(c).update("u1", _VLAN),
    "vlan.delete": lambda c: vlan.VlanService(c).delete("u1"),
    "vlan.reconfigure": lambda c: vlan.VlanService(c).reconfigure(),
    "vlan.apply_diff.add": lambda c: vlan.VlanService(c).apply_diff(vlan.Diff(adds=[_VLAN])),
    "vlan.apply_diff.update": lambda c: vlan.VlanService(c).apply_diff(
        vlan.Diff(updates=[(_VLAN_LIVE, _VLAN)])
    ),
    "vlan.apply_diff.delete": lambda c: vlan.VlanService(c).apply_diff(
        vlan.Diff(deletes=[_VLAN_LIVE])
    ),
    "alias.add": lambda c: alias.AliasService(c).add(_ALIAS),
    "alias.update": lambda c: alias.AliasService(c).update("u1", _ALIAS),
    "alias.delete": lambda c: alias.AliasService(c).delete("u1"),
    "alias.reconfigure": lambda c: alias.AliasService(c).reconfigure(),
    "alias.apply_diff.add": lambda c: alias.AliasService(c).apply_diff(alias.Diff(adds=[_ALIAS])),
    "cron.add": lambda c: cron_jobs.CronJobsService(c).add(_CRON),
    "cron.update": lambda c: cron_jobs.CronJobsService(c).update("u1", _CRON),
    "cron.delete": lambda c: cron_jobs.CronJobsService(c).delete("u1"),
    "cron.reconfigure": lambda c: cron_jobs.CronJobsService(c).reconfigure(),
    "cron.apply_diff.add": lambda c: cron_jobs.CronJobsService(c).apply_diff(
        cron_jobs.Diff(adds=[_CRON])
    ),
    "unbound_forward.add": lambda c: unbound_forward.UnboundForwardService(c).add(_FWD),
    "unbound_forward.update": lambda c: unbound_forward.UnboundForwardService(c).update("u1", _FWD),
    "unbound_forward.delete": lambda c: unbound_forward.UnboundForwardService(c).delete("u1"),
    "unbound_forward.reconfigure": lambda c: unbound_forward.UnboundForwardService(c).reconfigure(),
    "unbound_forward.apply_diff.add": lambda c: unbound_forward.UnboundForwardService(c).apply_diff(
        unbound_forward.Diff(adds=[_FWD])
    ),
    "unbound_host_alias.add": lambda c: unbound_host_alias.UnboundHostAliasService(c).add(
        _HOST_ALIAS
    ),
    "unbound_host_alias.update": lambda c: unbound_host_alias.UnboundHostAliasService(c).update(
        "u1", _HOST_ALIAS
    ),
    "unbound_host_alias.delete": lambda c: unbound_host_alias.UnboundHostAliasService(c).delete(
        "u1"
    ),
    "unbound_host_alias.reconfigure": lambda c: unbound_host_alias.UnboundHostAliasService(
        c
    ).reconfigure(),
    "unbound_host_alias.apply_diff.add": lambda c: unbound_host_alias.UnboundHostAliasService(
        c
    ).apply_diff(unbound_host_alias.Diff(adds=[_HOST_ALIAS])),
    "unbound_host_override.add": lambda c: unbound_host_override.UnboundHostOverrideService(c).add(
        _OVERRIDE
    ),
    "unbound_host_override.update": lambda c: unbound_host_override.UnboundHostOverrideService(
        c
    ).update("u1", _OVERRIDE),
    "unbound_host_override.delete": lambda c: unbound_host_override.UnboundHostOverrideService(
        c
    ).delete("u1"),
    "unbound_host_override.reconfigure": lambda c: unbound_host_override.UnboundHostOverrideService(
        c
    ).reconfigure(),
    "unbound_host_override.apply_diff.add": lambda c: (
        unbound_host_override.UnboundHostOverrideService(c).apply_diff(
            unbound_host_override.Diff(adds=[_OVERRIDE])
        )
    ),
    "kea.reconfigure": lambda c: KeaDHCPService(c).reconfigure(),
}


def _kea_call(op: str, version: str, kind: str) -> Call:
    def call(client: MagicMock) -> Any:
        method = getattr(KeaDHCPService(client), f"{op}_dhcpv{version}_{kind}")
        return method("u1", {}) if op == "update" else method("u1")

    return call


for _ver in ("4", "6"):
    for _kind in ("subnet", "reservation"):
        for _op in ("update", "delete"):
            _CASES[f"kea.{_op}_dhcpv{_ver}_{_kind}"] = _kea_call(_op, _ver, _kind)


@pytest.mark.parametrize("call", list(_CASES.values()), ids=list(_CASES))
def test_rejected_write_raises_api_error(call: Call) -> None:
    with pytest.raises(APIError, match=_DETAIL):
        call(_client())


@pytest.mark.parametrize("call", list(_CASES.values()), ids=list(_CASES))
def test_saved_write_does_not_raise(call: Call) -> None:
    client = opnsense_client_mock()
    client.request.return_value = {"result": "saved", "status": "ok"}
    call(client)


_RECONFIGURE_CASES = {k: v for k, v in _CASES.items() if k.endswith(".reconfigure")}


@pytest.mark.parametrize("call", list(_RECONFIGURE_CASES.values()), ids=list(_RECONFIGURE_CASES))
def test_reconfigure_status_failed_raises_api_error(call: Call) -> None:
    client = opnsense_client_mock()
    client.request.return_value = {"status": "failed"}
    with pytest.raises(APIError, match="status failed"):
        call(client)


def test_reconfigure_cases_cover_six_services_and_kea() -> None:
    assert len(_RECONFIGURE_CASES) == 7


def test_helper_raises_on_result_failed() -> None:
    with pytest.raises(APIError, match=_DETAIL):
        raise_on_failed_write(dict(_FAILED), "do thing")


def test_helper_raises_on_status_failed() -> None:
    with pytest.raises(APIError, match="rejected do thing: status failed"):
        raise_on_failed_write({"status": "failed"}, "do thing")


@pytest.mark.parametrize(
    "response",
    [{"result": "saved"}, {"status": "ok"}, {"status": "running"}, {}, [], None, "failed", 3],
)
def test_helper_passes_other_responses_through(response: Any) -> None:
    assert raise_on_failed_write(response, "do thing") is response
