"""The OPNsense plan fingerprint: what an apply would write, never raw live rows (#2083)."""

from __future__ import annotations

import dataclasses
import enum
import importlib
import io
import ipaddress
import pkgutil
import types
import typing
from pathlib import Path, PurePath
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

import infrafoundry.providers.opnsense as opnsense_pkg
from infrafoundry.core.approved_plan import plan_fingerprint
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.opnsense_direct_runner import OPNsenseDirectRunner
from infrafoundry.providers.opnsense.components.hasync_settings import HasyncSettingsManager
from infrafoundry.providers.opnsense.components.monit_settings import MonitSettingsManager
from infrafoundry.providers.opnsense.components.tailscale_auth import TailscaleAuthManager
from infrafoundry.providers.opnsense.services.hasync_settings import HasyncSettingsService
from infrafoundry.providers.opnsense.services.tailscale_auth import TailscaleAuthService
from infrafoundry.providers.opnsense.services.vlan import Diff, LiveVlan, VlanConfig

KEY = b"k" * 32
TYPE = "interfaces.vlans"
SECRETS_CM = "infrafoundry.providers.opnsense.components._secrets.ConfigManager"


def _vlan(name: str, tag: int = 10, description: str = "d") -> VlanConfig:
    return VlanConfig(name=name, device="igb0", tag=tag, description=description, priority=0)


def _live(tag: int, description: str = "old") -> LiveVlan:
    return LiveVlan(uuid=f"u{tag}", device="igb0", tag=tag, description=description, priority=0)


def _plan(diff: Any, key: bytes | None = KEY, **kwargs: Any) -> tuple[Any, str]:
    buffer = io.StringIO()
    runner = OPNsenseDirectRunner(Console(file=buffer, width=200, force_terminal=False))
    provider = MagicMock()
    provider._current_environment = "test-env"
    provider.name = "opnsense"
    manager = MagicMock()
    manager.plan.return_value = diff
    provider.get_direct_api_resource_types.return_value = {TYPE: MagicMock(return_value=manager)}
    resources = [ResourceConfig(name="v", type=TYPE, provider="opnsense", config={})]
    options = {"plan_key": key} if key is not None else {}
    with patch.object(OPNsenseDirectRunner, "_load_provider_resources", return_value=resources):
        result = runner.plan(provider, **options, **kwargs)
    return result, buffer.getvalue()


def _fp(diff: Any, key: bytes = KEY) -> str:
    return str(_plan(diff, key)[0]["fingerprint"])


def test_no_key_no_fingerprint() -> None:
    result, _ = _plan(Diff(adds=[_vlan("a")]), key=None)
    assert "fingerprint" not in result


def test_two_plans_of_the_same_state_match() -> None:
    assert _fp(Diff(adds=[_vlan("a")])) == _fp(Diff(adds=[_vlan("a")]))


def test_a_different_key_does_not_match() -> None:
    assert _fp(Diff(adds=[_vlan("a")])) != _fp(Diff(adds=[_vlan("a")]), b"o" * 32)


def test_the_order_the_device_listed_rows_in_does_not_count() -> None:
    one = Diff(adds=[_vlan("a", 1), _vlan("b", 2)], deletes=[_live(7), _live(8)])
    two = Diff(adds=[_vlan("b", 2), _vlan("a", 1)], deletes=[_live(8), _live(7)])
    assert _fp(one) == _fp(two)


@pytest.mark.parametrize(
    "other",
    [
        Diff(adds=[_vlan("a", 1)]),  # nothing else changed
        Diff(adds=[_vlan("a", 2)]),
        Diff(adds=[_vlan("a", 1)], deletes=[_live(9)]),
        Diff(updates=[(_live(1), _vlan("a", 1, description="x"))]),
    ],
)
def test_a_different_plan_does_not_match(other: Diff) -> None:
    base = Diff(adds=[_vlan("a", 1)], deletes=[_live(1)])
    assert _fp(base) != _fp(other)


def test_a_desired_value_change_in_an_update_does_not_match() -> None:
    one = Diff(updates=[(_live(1), _vlan("a", 1, description="x"))])
    two = Diff(updates=[(_live(1), _vlan("a", 1, description="y"))])
    assert _fp(one) != _fp(two)


def test_an_empty_plan_has_a_stable_fingerprint() -> None:
    assert _fp(Diff()) == _fp(Diff())
    assert _fp(Diff()) != _fp(Diff(adds=[_vlan("a")]))


def test_raw_live_rows_do_not_count() -> None:
    from infrafoundry.providers.opnsense.services.firewall_rule import (
        Diff as RuleDiff,
    )
    from infrafoundry.providers.opnsense.services.firewall_rule import (
        LiveFirewallRule,
    )

    fields = {f.name: f for f in dataclasses.fields(LiveFirewallRule)}
    assert "raw" in fields
    required = {
        name: ("x" if f.type in ("str", str) else None)
        for name, f in fields.items()
        if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
    }
    values: Any = required
    first = LiveFirewallRule(**values, raw={"counter": 1})
    second = LiveFirewallRule(**values, raw={"counter": 99})
    one, two = RuleDiff(deletes=[first]), RuleDiff(deletes=[second])
    assert plan_fingerprint(KEY, OPNsenseDirectRunner._diff_material("firewall.rules", one)) == (
        plan_fingerprint(KEY, OPNsenseDirectRunner._diff_material("firewall.rules", two))
    )


def test_the_printed_output_is_unchanged_by_the_key() -> None:
    _, with_key = _plan(Diff(adds=[_vlan("a")]))
    _, without = _plan(Diff(adds=[_vlan("a")]), key=None)
    assert with_key == without


def test_a_plan_that_cannot_be_fingerprinted_fails_without_the_value() -> None:
    class Odd:
        pass

    class BadDiff:
        is_empty = False
        adds: typing.ClassVar[list[Any]] = [Odd()]
        updates: typing.ClassVar[list[Any]] = []
        deletes: typing.ClassVar[list[Any]] = []
        locked: typing.ClassVar[list[Any]] = []

    result, _ = _plan(BadDiff())
    assert result["success"] is False
    assert "Odd" in result["error"] and "0x" not in result["error"]


_SUPPORTED = (
    str,
    int,
    float,
    bool,
    type(None),
    bytes,
    PurePath,
    enum.Enum,
    ipaddress.IPv4Address,
    ipaddress.IPv6Address,
    ipaddress.IPv4Network,
    ipaddress.IPv6Network,
)


def _unsupported(tp: Any, seen: set[Any], where: str) -> list[str]:
    origin = typing.get_origin(tp)
    if tp is typing.Any or isinstance(tp, typing.TypeVar):
        return []
    if origin is None:
        if not isinstance(tp, type):
            return []
        if issubclass(tp, _SUPPORTED) or tp in (dict, list, tuple, set, frozenset):
            return []
        if not dataclasses.is_dataclass(tp):
            return [f"{where}: {tp!r}"]
        if tp in seen:
            return []
        seen.add(tp)
        hints = typing.get_type_hints(tp)
        found: list[str] = []
        for f in dataclasses.fields(tp):
            if f.name != "raw":
                found += _unsupported(hints.get(f.name, typing.Any), seen, f"{where}.{f.name}")
        return found
    if origin in (typing.Union, types.UnionType):
        return [m for a in typing.get_args(tp) for m in _unsupported(a, seen, where)]
    if origin is typing.Literal:
        return []
    return [
        m for a in typing.get_args(tp) if a is not Ellipsis for m in _unsupported(a, seen, where)
    ]


def test_every_opnsense_diff_class_can_be_fingerprinted() -> None:
    """Every field of every ``Diff`` dataclass is made of types the fingerprint supports."""
    checked = 0
    problems: list[str] = []
    for info in pkgutil.walk_packages(opnsense_pkg.__path__, f"{opnsense_pkg.__name__}."):
        module = importlib.import_module(info.name)
        for name, cls in vars(module).items():
            is_diff = (
                isinstance(cls, type)
                and name.endswith("Diff")
                and cls.__module__ == module.__name__
            )
            if is_diff and dataclasses.is_dataclass(cls):
                checked += 1
                problems += _unsupported(cls, set(), f"{module.__name__}.{name}")
    assert checked >= 20
    assert problems == []


@pytest.mark.parametrize(
    "diff",
    [
        # the non-dataclass diffs: tuples, dicts and strings only
        {"adds": [("lan", {"a": "1"})], "updates": [("lan", {"a": "1"}, {"a": "2"})]},
        {"adds": [{"tunable": "x", "value": "1"}], "updates": [], "live": {}},
    ],
)
def test_non_dataclass_diff_entries_can_be_fingerprinted(diff: dict[str, Any]) -> None:
    holder = types.SimpleNamespace(is_empty=False, deletes=[], **diff)
    material = OPNsenseDirectRunner._diff_material("x.y", holder)
    assert len(plan_fingerprint(KEY, material)) == 64


# -- singletons that print their secrets redacted ----------------------------------------


def _cm(secrets: dict[str, Any]) -> MagicMock:
    env = MagicMock()
    env.secrets = secrets
    cls = MagicMock()
    cls.return_value.load_environment.return_value = env
    return cls


def _secret_fingerprint(
    manager_cls: type[Any],
    service_path: str,
    service: Any,
    secrets: dict[str, Any],
    resource: ResourceConfig,
    tmp_path: Path,
) -> tuple[str, Any]:
    with patch(service_path) as cls, patch(SECRETS_CM, _cm(secrets)):
        cls.from_environment.return_value = service
        diff = manager_cls(tmp_path).plan("env", [resource])
    return plan_fingerprint(KEY, OPNsenseDirectRunner._diff_material(resource.type, diff)), diff


def _singleton(kind: str, **config: Any) -> ResourceConfig:
    return ResourceConfig(name=kind, type=kind, provider="opnsense", config=config)


def test_a_changed_hasync_password_changes_the_fingerprint(tmp_path: Path) -> None:
    path = "infrafoundry.providers.opnsense.components.hasync_settings.HasyncSettingsService"
    live = {
        "hasync": {
            "disablepreempt": "0",
            "pfsyncinterface": {"": {"selected": 1}},
            "pfsyncpeerip": "",
            "pfsyncversion": {"1400": {"selected": 1}},
            "username": "",
            "password": "",
            "syncitems": {},
        }
    }
    service = HasyncSettingsService(MagicMock())
    service.client.request.return_value = live  # type: ignore[attr-defined]
    uri = "secret://env_secrets/opnsense/hasync/password"
    resource = _singleton("hasync.settings", username="fw-test-sync", password=uri)
    one, diff = _secret_fingerprint(
        HasyncSettingsManager,
        path,
        service,
        {"opnsense": {"hasync": {"password": "FAKE-PASSWORD-ONE"}}},
        resource,
        tmp_path,
    )
    two, _ = _secret_fingerprint(
        HasyncSettingsManager,
        path,
        service,
        {"opnsense": {"hasync": {"password": "FAKE-PASSWORD-TWO"}}},
        resource,
        tmp_path,
    )
    same, _ = _secret_fingerprint(
        HasyncSettingsManager,
        path,
        service,
        {"opnsense": {"hasync": {"password": "FAKE-PASSWORD-ONE"}}},
        resource,
        tmp_path,
    )
    assert one != two
    assert one == same
    for text in (repr(diff), repr(diff.updates), one):
        assert "FAKE-PASSWORD" not in text


def test_a_changed_tailscale_key_changes_the_fingerprint(tmp_path: Path) -> None:
    path = "infrafoundry.providers.opnsense.components.tailscale_auth.TailscaleAuthService"
    service = TailscaleAuthService(MagicMock())
    service.client.request.return_value = {  # type: ignore[attr-defined]
        "authentication": {"loginServer": "https://controlplane.example.com", "preAuthKey": ""}
    }
    uri = "secret://env_secrets/opnsense/tailscale/auth/pre_auth_key"
    resource = _singleton("tailscale.auth", pre_auth_key=uri, update_pre_auth_key=True)

    def secrets(value: str) -> dict[str, Any]:
        return {"opnsense": {"tailscale": {"auth": {"pre_auth_key": value}}}}

    one, diff = _secret_fingerprint(
        TailscaleAuthManager, path, service, secrets("FAKE-AUTH-ONE"), resource, tmp_path
    )
    two, _ = _secret_fingerprint(
        TailscaleAuthManager, path, service, secrets("FAKE-AUTH-TWO"), resource, tmp_path
    )
    assert one != two
    assert "FAKE-AUTH" not in repr(diff)


def test_a_changed_monit_password_changes_the_fingerprint(tmp_path: Path) -> None:
    from infrafoundry.providers.opnsense.services.monit_settings import MonitSettingsService
    from tests.helpers.mocks import opnsense_client_mock
    from tests.helpers.opnsense_monit import FakeMonitBox, single

    uri = "secret://env_secrets/opnsense/monit/settings/httpd_password"
    box = FakeMonitBox()
    client = opnsense_client_mock()
    client.request.side_effect = box.request
    service = MonitSettingsService(client)
    resource = single("monit.settings", httpd_password=uri)
    path = "infrafoundry.providers.opnsense.components.monit_settings.MonitSettingsService"

    def secrets(value: str) -> dict[str, Any]:
        return {"opnsense": {"monit": {"settings": {"httpd_password": value}}}}

    one, diff = _secret_fingerprint(
        MonitSettingsManager, path, service, secrets("FAKE-MONIT-ONE"), resource, tmp_path
    )
    two, _ = _secret_fingerprint(
        MonitSettingsManager, path, service, secrets("FAKE-MONIT-TWO"), resource, tmp_path
    )
    again, _ = _secret_fingerprint(
        MonitSettingsManager, path, service, secrets("FAKE-MONIT-ONE"), resource, tmp_path
    )
    assert one != two
    assert one == again
    assert "FAKE-MONIT" not in repr(diff)


def test_runtime_interface_addresses_do_not_count() -> None:
    from infrafoundry.providers.opnsense.services.interface_assignment import (
        Diff as AssignDiff,
    )
    from infrafoundry.providers.opnsense.services.interface_assignment import (
        LiveInterfaceAssignment,
    )

    def live(address: str) -> LiveInterfaceAssignment:
        return LiveInterfaceAssignment(
            identifier="lan",
            device="em0",
            description="x",
            is_physical=True,
            ipv4={"ipaddr": "dhcp"},
            ipv6={},
            macaddr="",
            mtu=1500,
            raw={"ipv4": [{"ipaddr": f"{address}/24"}]},
        )

    one, two = AssignDiff(deletes=[live("192.0.2.10")]), AssignDiff(deletes=[live("192.0.2.20")])
    material = OPNsenseDirectRunner._diff_material
    assert plan_fingerprint(KEY, material("interfaces.assignments", one)) == plan_fingerprint(
        KEY, material("interfaces.assignments", two)
    )
