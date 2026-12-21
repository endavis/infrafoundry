"""Unit tests for the OPNsense plan details (#2080)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.plan_details import FieldChange, ResourceChange, render_changes
from infrafoundry.providers.opnsense import plan_details as pd
from infrafoundry.providers.opnsense.components._singleton import SingletonDiff
from infrafoundry.providers.opnsense.plan_details import (
    SAFE_FIELDS,
    Delta,
    DescribesChanges,
    compare,
    field_differences,
    make_delta,
    mapping_deltas,
    payload_deltas,
    safe_change,
    singleton_changes,
)
from infrafoundry.providers.opnsense.services import cron_jobs, gateway, static_route, virtual_ip

TYPE = "test.type"


@pytest.fixture(autouse=True)
def _allow(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the made-up type an allow-list so ``safe_change`` can be tested on its own."""
    monkeypatch.setitem(
        SAFE_FIELDS,
        TYPE,
        frozenset({"name", "list", "token", "description", "enabled", "n"}),
    )


class TestSafeChange:
    def test_allowed_scalar_shows_old_and_new(self) -> None:
        assert safe_change(TYPE, Delta("name", "a", "b")) == FieldChange("name", "a", "b")

    def test_field_not_on_the_allow_list_is_hidden(self) -> None:
        change = safe_change(TYPE, Delta("other", "a", "b"))
        assert change.hidden
        assert change.old == "" and change.new == ""

    def test_unknown_type_is_hidden(self) -> None:
        assert safe_change("no.such.type", Delta("name", "a", "b")).hidden

    def test_secret_looking_field_name_is_hidden_even_when_listed(self) -> None:
        # ``token`` is in the allow-list of the fixture: the name pattern still wins.
        assert safe_change(TYPE, Delta("token", "a", "b")).hidden

    @pytest.mark.parametrize(
        "name",
        [
            "password",
            "passwd",
            "client_secret",
            "api_token",
            "psk",
            "hmac",
            "eab_hmac",
            "private_key",
            "privatekey",
            "credentials",
            "otp_seed",
            "apikeys",
            "api_key",
            "authkey",
            "pre_auth_key",
            "authorizedkeys",
            "key",
            "tls_key",
            "prv",
            "crt",
            "csr",
        ],
    )
    def test_secret_name_pattern(self, name: str) -> None:
        assert pd.SECRET_NAME.search(name)

    @pytest.mark.parametrize(
        "name", ["description", "keepalive_interval", "tls_key_ref", "monitor"]
    )
    def test_ordinary_names_do_not_match(self, name: str) -> None:
        assert not pd.SECRET_NAME.search(name)

    @pytest.mark.parametrize(
        "value",
        [
            "-----BEGIN CERTIFICATE-----",
            "tskey-auth-abc",
            "https://user:pw@example.com/",
            "https://example.com/?t=1",
            "https://example.com/hook/abc",
            "A" * 32,
            "a\nb",
        ],
    )
    def test_value_guard_hides_a_listed_field(self, value: str) -> None:
        assert safe_change(TYPE, Delta("name", "ok", value)).hidden
        assert safe_change(TYPE, Delta("name", value, "ok")).hidden

    def test_value_guard_boundary(self) -> None:
        assert not safe_change(TYPE, Delta("name", "a", "A" * 31)).hidden
        assert safe_change(TYPE, Delta("name", "a", "A" * 32)).hidden

    def test_non_scalar_value_is_hidden(self) -> None:
        assert safe_change(TYPE, Delta("name", {"a": 1}, "b")).hidden
        assert safe_change(TYPE, Delta("list", [{"a": 1}], ["b"])).hidden

    def test_none_and_bool_values(self) -> None:
        assert safe_change(TYPE, Delta("enabled", None, True)) == FieldChange("enabled", "", "true")
        assert safe_change(TYPE, Delta("n", 1, 2)) == FieldChange("n", "1", "2")

    def test_value_text_is_cleaned(self) -> None:
        change = safe_change(TYPE, Delta("name", "a\x1b[0m", "b\u202e"))
        assert change == FieldChange("name", "a[0m", "b")

    def test_delta_repr_never_holds_the_values(self) -> None:
        text = repr(Delta("name", "OLDVALUE", "NEWVALUE"))
        assert "OLDVALUE" not in text and "NEWVALUE" not in text

    def test_make_delta_drops_values_of_a_secret_field(self) -> None:
        delta = make_delta("password", "old", "new")
        assert delta.old is None and delta.new is None
        assert make_delta("name", "old", "new").old == "old"


class TestListChanges:
    def test_short_lists_show_inline(self) -> None:
        change = safe_change(TYPE, Delta("list", ["a", "b"], ["b", "c"]))
        assert change == FieldChange("list", "a, b", "b, c")

    def test_same_items_reordered_say_so(self) -> None:
        change = safe_change(TYPE, Delta("list", ["a", "b"], ["b", "a"]))
        assert change.text == "order changed"

    def test_sets_are_listed_in_order(self) -> None:
        change = safe_change(TYPE, Delta("list", frozenset({"b", "a"}), frozenset({"a"})))
        assert change == FieldChange("list", "a, b", "a")

    def test_five_items_stay_inline_six_switch_to_additions_and_removals(self) -> None:
        five = [str(i) for i in range(5)]
        assert safe_change(TYPE, Delta("list", five, [*five[:4], "x"])).old == "0, 1, 2, 3, 4"
        six = [str(i) for i in range(6)]
        change = safe_change(TYPE, Delta("list", six, [*six[:5], "x"]))
        assert change.text == "+x, -5"

    def test_long_additions_are_capped_with_a_count(self) -> None:
        old = [f"o{i}" for i in range(6)]
        new = [f"n{i}" for i in range(8)]
        change = safe_change(TYPE, Delta("list", old, new))
        assert change.text is not None
        assert change.text.startswith("+n0, +n1, +n2, +n3, +n4, and 3 more +")
        assert "-o4" in change.text and "and 1 more -" in change.text

    def test_a_secret_item_hides_the_whole_field(self) -> None:
        assert safe_change(TYPE, Delta("list", ["a"], ["tskey-auth-x"])).hidden

    def test_empty_list_to_items(self) -> None:
        assert safe_change(TYPE, Delta("list", [], ["a"])) == FieldChange("list", "", "a")


class TestDeltaBuilders:
    def test_payload_deltas_compare_as_strings_and_skip(self) -> None:
        payload = {"a": 1, "b": "x", "origin": "cron"}
        deltas = payload_deltas(
            payload, lambda key: {"a": "1", "b": "y"}.get(key, ""), skip=["origin"]
        )
        assert [(d.field, d.old, d.new) for d in deltas] == [("b", "y", "x")]

    def test_mapping_deltas_compare_only_declared_keys(self) -> None:
        deltas = mapping_deltas({"a": "1", "b": "2"}, {"a": "1", "c": "3"})
        assert [(d.field, d.old, d.new) for d in deltas] == [("c", None, "3")]

    def test_mapping_deltas_set_fields_ignore_order(self) -> None:
        live = {"s": frozenset({"a", "b"})}
        assert mapping_deltas(live, {"s": ["b", "a"]}, set_fields=["s"]) == []
        assert len(mapping_deltas(live, {"s": ["a"]}, set_fields=["s"])) == 1
        assert len(mapping_deltas({}, {"s": ["a"]}, set_fields=["s"])) == 1
        assert mapping_deltas({}, {"s": []}, set_fields=["s"]) == []

    def test_field_differences_use_every_key_in_order(self) -> None:
        deltas = field_differences({"b": "1", "a": "x"}, {"b": "1", "c": "y"})
        assert [(d.field, d.old, d.new) for d in deltas] == [("a", "x", None), ("c", None, "y")]

    def test_compare_appends_only_a_difference(self) -> None:
        deltas: list[Delta] = []
        compare(deltas, "a", 1, 1)
        compare(deltas, "b", 1, 2)
        assert [d.field for d in deltas] == ["b"]


class _Item:
    def __init__(self, name: str | None, managed_name: str | None = None) -> None:
        self.name = name
        self.managed_name = managed_name


class _Diff(DescribesChanges):
    def __init__(self) -> None:
        self.adds = [_Item("new")]
        self.updates = [(_Item(None, "live"), _Item("changed"))]
        self.deletes = [_Item(None, "gone"), _Item(None, None)]

    def _update_deltas(self, have: Any, want: Any) -> list[Delta]:
        return [Delta("name", "a", "b"), Delta("hidden_field", "x", "y")]


class TestDescribesChanges:
    def test_lists_adds_updates_and_deletes(self) -> None:
        changes = _Diff().describe_changes(TYPE)
        assert [(c.action, c.name) for c in changes] == [
            ("add", "new"),
            ("update", "changed"),
            ("delete", "gone"),
            ("delete", f"{TYPE} #2"),
        ]
        assert changes[1].fields == (
            FieldChange("name", "a", "b"),
            FieldChange("hidden_field", hidden=True),
        )

    def test_secret_identity_types_use_a_neutral_label(self) -> None:
        class Secret(_Diff):
            SECRET_IDENTITY = True

        names = [c.name for c in Secret().describe_changes(TYPE)]
        assert names == [f"{TYPE} #1", f"{TYPE} #1", f"{TYPE} #1", f"{TYPE} #2"]

    def test_secret_looking_names_get_a_neutral_label(self) -> None:
        diff = _Diff()
        diff.adds = [_Item("tskey-auth-SENTINEL")]
        assert diff.describe_changes(TYPE)[0].name == f"{TYPE} #1"


class TestSingletonChanges:
    def test_singleton_diff_describes_update_and_adds(self) -> None:
        diff = SingletonDiff(
            {"x": "1"},
            adds=[{"plugin": "os-acme-client"}, {"plugin": "tskey-auth-SENTINEL"}],
            deltas=[Delta("name", "a", "b")],
        )
        changes = diff.describe_changes(TYPE)
        assert [(c.action, c.name) for c in changes] == [
            ("add", "os-acme-client"),
            ("add", f"{TYPE} #2"),
            ("update", TYPE),
        ]
        assert changes[2].fields == (FieldChange("name", "a", "b"),)

    def test_in_sync_singleton_lists_nothing(self) -> None:
        assert SingletonDiff(None, deltas=[]).describe_changes(TYPE) == []

    def test_update_without_deltas_lists_the_type_alone(self) -> None:
        assert SingletonDiff({"x": "1"}).describe_changes(TYPE) == [
            ResourceChange("update", TYPE, ())
        ]

    def test_singleton_changes_helper(self) -> None:
        changes = singleton_changes(TYPE, "me", [Delta("name", "a", "b")], adds=["p"])
        assert [c.action for c in changes] == ["add", "update"]
        assert singleton_changes(TYPE, "me", None) == []


def _lines(changes: list[ResourceChange]) -> list[str]:
    return [line.plain for line in render_changes(changes)]


class TestFamilies:
    """The services' ``field_deltas`` agree with ``_needs_update`` and name the fields."""

    def test_cron_job_update_lists_fields_and_skips_origin(self) -> None:
        want = cron_jobs.CronJobConfig(name="nightly", command="/usr/bin/backup", minutes="30")
        raw = {
            key: str(value) for key, value in want.to_payload()["job"].items() if key != "origin"
        }
        raw["origin"] = "AcmeClient"
        have = cron_jobs.LiveCronJob(
            uuid="u", managed_name="nightly", description="", origin="AcmeClient", raw=raw
        )
        assert cron_jobs.field_deltas(have, want) == []
        assert not cron_jobs._needs_update(have, want)
        raw["minutes"] = "0"
        deltas = cron_jobs.field_deltas(have, want)
        assert [(d.field, d.old, d.new) for d in deltas] == [("minutes", "0", "30")]
        assert cron_jobs._needs_update(have, want)

    def test_gateway_unset_monitor_equal_to_the_gateway_is_no_change(self) -> None:
        want = gateway.GatewayConfig(
            name="gw", interface="wan", protocol="inet", gateway="192.0.2.1", monitor=""
        )
        raw = {k: str(v) for k, v in want.to_payload()["gateway_item"].items()}
        raw["monitor"] = "192.0.2.1"
        have = gateway.LiveGateway(uuid="u", name="gw", is_managed=True, raw=raw)
        assert gateway.field_deltas(have, want) == []
        assert not gateway._needs_update(have, want)
        raw["monitor"] = "198.51.100.1"
        assert [d.field for d in gateway.field_deltas(have, want)] == ["monitor"]
        assert gateway._needs_update(have, want)

    def test_static_route_enabled_uses_the_live_inverse_flag(self) -> None:
        want = static_route.StaticRouteConfig(name="r", network="192.0.2.0/24", gateway="gw")
        raw = {k: str(v) for k, v in want.to_payload()["route"].items()}
        raw.pop("enabled")
        raw["disabled"] = "1"
        have = static_route.LiveStaticRoute(uuid="u", network="192.0.2.0/24", gateway="gw", raw=raw)
        deltas = static_route.field_deltas(have, want)
        assert [(d.field, d.old, d.new) for d in deltas] == [("enabled", "0", "1")]
        assert static_route._needs_update(have, want)
        raw["disabled"] = "0"
        assert static_route.field_deltas(have, want) == []
        assert not static_route._needs_update(have, want)

    def test_virtual_ip_compares_the_combined_network(self) -> None:
        want = virtual_ip.VirtualIPConfig(
            name="vip", interface="lan", mode="ipalias", address="192.0.2.5", network="24"
        )
        raw = {k: str(v) for k, v in want.to_payload()["vip"].items()}
        raw["subnet"] = "192.0.2.5"
        raw["subnet_bits"] = "24"
        have = virtual_ip.LiveVirtualIP(
            uuid="u", interface="lan", mode="ipalias", address="192.0.2.5", vhid="", raw=raw
        )
        assert virtual_ip.field_deltas(have, want) == []
        assert not virtual_ip._needs_update(have, want)
        raw["subnet_bits"] = "25"
        deltas = virtual_ip.field_deltas(have, want)
        assert [(d.field, d.old, d.new) for d in deltas] == [
            ("network", "192.0.2.5/25", "192.0.2.5/24")
        ]
        assert virtual_ip._needs_update(have, want)

    def test_update_of_a_service_diff_prints_old_and_new(self) -> None:
        want = static_route.StaticRouteConfig(
            name="r", network="192.0.2.0/24", gateway="gw", description="new"
        )
        raw = {k: str(v) for k, v in want.to_payload()["route"].items()}
        raw["descr"] = "old"
        have = static_route.LiveStaticRoute(uuid="u", network="192.0.2.0/24", gateway="gw", raw=raw)
        diff = static_route.Diff(updates=[(have, want)], deletes=[have])
        changes = diff.describe_changes("routing.static")
        assert _lines(changes) == [
            "    ~ r",
            "        descr: old -> new",
            "    - 192.0.2.0/24 via gw",
        ]
