"""Unit tests for ``KeaDHCPv6HAManager`` (#2176)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense.components.kea_dhcp6_ha import KeaDHCPv6HAManager
from infrafoundry.providers.opnsense.services.kea_dhcp6_ha import KeaHASettingsV6Service

SERVICE_PATH = "infrafoundry.providers.opnsense.components.kea_dhcp6_ha.KeaHASettingsV6Service"


def _resource(**config: Any) -> ResourceConfig:
    return ResourceConfig(
        name="kea.dhcp6.ha", type="kea.dhcp6.ha", provider="opnsense", config=config
    )


def _run(method: str, tmp_path: Path, **config: Any) -> tuple[Any, KeaHASettingsV6Service]:
    service = KeaHASettingsV6Service(MagicMock())
    ha = {"enabled": "0", "this_server_name": "", "max_unacked_clients": "2"}
    service.client.request.return_value = {"dhcpv6": {"ha": ha}}  # type: ignore[attr-defined]
    service.set_settings = MagicMock(return_value={"result": "saved"})  # type: ignore[method-assign]
    with patch(SERVICE_PATH) as cls:
        cls.from_environment.return_value = service
        result = getattr(KeaDHCPv6HAManager(tmp_path), method)("env", [_resource(**config)])
    paths = [c.args[1] for c in service.client.request.call_args_list]  # type: ignore[attr-defined]
    assert paths == ["kea/dhcpv6/get"]
    return result, service


def test_hook_key() -> None:
    assert KeaDHCPv6HAManager.FINALIZATION_HOOK == "kea_reconfigure"


def test_plan_in_sync_and_drift(tmp_path: Path) -> None:
    diff, _ = _run("plan", tmp_path, enabled=False)
    assert diff.is_empty
    diff, _ = _run("plan", tmp_path, enabled=True)
    assert len(diff.updates) == 1


def test_apply_writes_dhcpv6_once_with_its_own_address(tmp_path: Path) -> None:
    result, service = _run("apply", tmp_path, enabled=True)
    (outcome,) = result["resource_outcomes"]
    assert outcome.address == "opnsense_kea_dhcp6_ha.settings"
    assert outcome.resource_name == "kea.dhcp6.ha"
    payload = service.set_settings.call_args.args[0]  # type: ignore[attr-defined]
    assert payload["dhcpv6"]["ha"]["enabled"] == "1"


def test_destroy_is_noop_and_ids_are_global(tmp_path: Path) -> None:
    manager = KeaDHCPv6HAManager(tmp_path)
    assert manager.destroy("env", [_resource(enabled=True)])["resources_destroyed"] == 0
    assert manager.get_resource_ids("env", [_resource()]) == {"kea.dhcp6.ha": "global"}


def test_two_resources_rejected(tmp_path: Path) -> None:
    with pytest.raises(InvalidConfigurationError, match=r"kea\.dhcp6\.ha"):
        KeaDHCPv6HAManager(tmp_path).plan("env", [_resource(), _resource()])
