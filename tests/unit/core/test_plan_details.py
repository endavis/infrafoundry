"""Unit tests for ``infrafoundry.core.plan_details`` (#2080)."""

from __future__ import annotations

from typing import Any, ClassVar
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from infrafoundry.core.plan_details import (
    DEFERRED_NOTE,
    FieldChange,
    ResourceChange,
    clean_multiline,
    clean_text,
    describe,
    fallback_changes,
    has_deferred,
    looks_secret_text,
    render_changes,
    safe_name,
)


def _plain(changes: list[ResourceChange], *, verbose: bool = False) -> list[str]:
    return [line.plain for line in render_changes(changes, verbose=verbose)]


def _printed(changes: list[ResourceChange]) -> str:
    """What a console shows for the rendered lines (markup and styles applied)."""
    console = Console(record=True, width=200, force_terminal=False)
    for line in render_changes(changes):
        console.print(line)
    return console.export_text()


class TestCleanText:
    def test_newlines_and_tabs_become_spaces(self) -> None:
        assert clean_text("a\nb\r\nc\td") == "a b  c d"

    def test_drops_control_bidi_and_private_use_characters(self) -> None:
        assert clean_text("a\x1b[31mb\u202ec\u200bd\ue000") == "a[31mbcd"

    def test_truncates_with_an_ellipsis_at_the_limit(self) -> None:
        assert clean_text("x" * 10, limit=10) == "x" * 10
        assert clean_text("x" * 11, limit=10) == "x" * 9 + "…"

    def test_non_text_is_stringified(self) -> None:
        assert clean_text(42) == "42"

    def test_multiline_keeps_newlines_but_drops_controls(self) -> None:
        assert clean_multiline("a\nb\x1b[0m\u202e\r\tc") == "a\nb[0m c"


class TestLooksSecretText:
    @pytest.mark.parametrize(
        "value",
        [
            "line one\nline two",
            "-----BEGIN " + "PRIV" + "ATE KEY-----",
            "tskey-auth-abc",
            "https://user:pw@example.com/",
            "https://example.com/?token=abc",
            "https://example.com/#frag",
            "https://example.com/hook/abc",
            "A" * 32,
            "AbC0" * 9,
            "a" * 32,
            'username "svc" password "pw"',
            'if failed port 80 protocol http username "x" password "y" then alert',
            "Authorization: Basic abcdef",
            "Authorization: Bearer abcdefghijkl",
            "token=abc",
            "secret: abc",
        ],
    )
    def test_flags(self, value: str) -> None:
        assert looks_secret_text(value)

    @pytest.mark.parametrize(
        "value",
        [
            "192.0.2.1",
            "allow-guest-clients-to-the-dns-resolver-over-udp",
            "allow_guest_clients_to_the_dns_resolver_over_udp",
            "123e4567-e89b-12d3-a456-426614174000",
            "https://example.com/",
            "https://example.com",
            "a" * 31,
            "",
            "password server",
            "Guest network (no token needed)",
            "secret garden wifi",
            "username policy",
        ],
    )
    def test_allows(self, value: str) -> None:
        assert not looks_secret_text(value)

    def test_run_boundary_is_32_characters(self) -> None:
        assert not looks_secret_text("A" * 31)
        assert looks_secret_text("A" * 32)


class TestSafeName:
    def test_clean_name_is_kept(self) -> None:
        assert safe_name("guest-dhcp", "x") == "guest-dhcp"

    def test_secret_looking_or_missing_name_gets_the_fallback(self) -> None:
        assert safe_name("tskey-auth-abc", "type #1") == "type #1"
        assert safe_name("", "type #1") == "type #1"
        assert safe_name(None, "type #1") == "type #1"
        assert safe_name(b"bytes", "type #1") == "type #1"

    def test_controls_are_dropped(self) -> None:
        assert safe_name("a\x1bb\nc", "x") == "ab c"

    def test_name_of_only_controls_gets_the_fallback(self) -> None:
        assert safe_name("\x1b\u202e", "type #1") == "type #1"


class TestRender:
    def test_add_update_delete_with_fields(self) -> None:
        changes = [
            ResourceChange("add", "new-one"),
            ResourceChange(
                "update",
                "guest-dhcp",
                (
                    FieldChange("option_data.routers", old="192.0.2.1", new=""),
                    FieldChange("pools", old="", new="192.0.2.10-192.0.2.20"),
                    FieldChange("password", hidden=True),
                    FieldChange("dns", text="+a, -b"),
                ),
            ),
            ResourceChange("delete", "old-one"),
        ]
        assert _plain(changes) == [
            "    + new-one",
            "    ~ guest-dhcp",
            "        option_data.routers: 192.0.2.1 -> (empty)",
            "        pools: (empty) -> 192.0.2.10-192.0.2.20",
            "        password: (changed)",
            "        dns: +a, -b",
            "    - old-one",
        ]

    def test_markup_ansi_newline_and_bidi_are_literal_or_dropped(self) -> None:
        nasty = "[bold red]x[/bold red]\x1b[31m\nsecond\u202eline"
        changes = [
            ResourceChange("add", nasty),
            ResourceChange("update", "n", (FieldChange("f", old=nasty, new="v\x1b]0;t\x07"),)),
        ]
        lines = _plain(changes)
        assert lines[0] == "    + [bold red]x[/bold red][31m secondline"
        assert lines[2] == "        f: [bold red]x[/bold red][31m secondline -> v]0;t"
        printed = _printed(changes)
        assert "[bold red]x[/bold red]" in printed
        assert "\x1b" not in printed
        assert "\u202e" not in printed

    def test_a_name_that_looks_secret_is_hidden_when_rendered(self) -> None:
        secret = "tskey-auth-SENTINEL"
        lines = _plain([ResourceChange("add", secret), ResourceChange("delete", secret)])
        assert lines == ["    + (name hidden)", "    - (name hidden)"]

    def test_fields_of_a_hidden_value_never_print_values(self) -> None:
        change = FieldChange("password", old="OLDSECRET", new="NEWSECRET", hidden=True)
        assert _plain([ResourceChange("update", "u", (change,))])[1].endswith("password: (changed)")
        assert "SECRET" not in "".join(_plain([ResourceChange("update", "u", (change,))]))

    def test_cap_is_twenty_per_action_and_the_rest_is_named_on_one_line(self) -> None:
        adds = [ResourceChange("add", f"r{i}") for i in range(21)]
        lines = _plain(adds)
        assert lines[:20] == [f"    + r{i}" for i in range(20)]
        assert lines[20] == "    + and 1 more: r20"
        assert len(lines) == 21

    def test_exactly_twenty_have_no_overflow_line(self) -> None:
        assert len(_plain([ResourceChange("add", f"r{i}") for i in range(20)])) == 20

    def test_caps_apply_per_action(self) -> None:
        changes = [ResourceChange("add", f"a{i}") for i in range(21)]
        changes += [ResourceChange("delete", f"d{i}") for i in range(3)]
        lines = _plain(changes)
        assert "    - d2" in lines
        assert "    + and 1 more: a20" in lines

    def test_verbose_lifts_the_caps(self) -> None:
        many = [ResourceChange("add", f"r{i}") for i in range(30)]
        assert len(_plain(many, verbose=True)) == 30
        fields = tuple(FieldChange(f"f{i}", old="1", new="2") for i in range(25))
        capped = _plain([ResourceChange("update", "n", fields)])
        assert len(capped) == 1 + 20 + 1
        assert "5 more field" in capped[-1]
        assert len(_plain([ResourceChange("update", "n", fields)], verbose=True)) == 26

    def test_empty_input_renders_nothing(self) -> None:
        assert _plain([]) == []


class TestFallbackAndDescribe:
    def test_names_only_in_action_order(self) -> None:
        class Named:
            def __init__(self, name: str) -> None:
                self.name = name

        class Diff:
            adds: ClassVar[list[Any]] = [Named("a")]
            updates: ClassVar[list[Any]] = [(Named("live"), Named("b"))]
            deletes: ClassVar[list[Any]] = [Named("c")]

        changes = fallback_changes(Diff(), "t")
        assert [(c.action, c.name) for c in changes] == [
            ("add", "a"),
            ("update", "b"),
            ("delete", "c"),
        ]
        assert all(c.fields == () for c in changes)

    def test_an_entry_without_a_text_name_is_unnamed_never_repr(self) -> None:
        class Diff:
            adds: ClassVar[list[Any]] = [object(), {"password": "SENTINEL"}]
            updates: ClassVar[list[Any]] = []
            deletes: ClassVar[list[Any]] = []

        names = [c.name for c in fallback_changes(Diff(), "t")]
        assert names == ["(unnamed)", "(unnamed)"]

    def test_a_secret_looking_name_gets_a_neutral_label(self) -> None:
        class Entry:
            name = "tskey-auth-SENTINEL"

        class Diff:
            adds: ClassVar[list[Any]] = [Entry()]
            updates: ClassVar[list[Any]] = []
            deletes: ClassVar[list[Any]] = []

        assert [c.name for c in fallback_changes(Diff(), "tailscale.auth")] == ["tailscale.auth #1"]

    def test_magic_mock_diff_lists_nothing(self) -> None:
        assert fallback_changes(MagicMock(), "t") == []
        assert describe(MagicMock(), "t") == []

    def test_describe_uses_the_diffs_own_method(self) -> None:
        class Diff:
            def describe_changes(self, type_name: str) -> list[ResourceChange]:
                return [ResourceChange("add", type_name)]

        assert describe(Diff(), "x") == [ResourceChange("add", "x")]

    def test_describe_falls_back_when_the_method_raises_and_logs_only_the_class(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        class Entry:
            name = "plain"

        class Diff:
            adds: ClassVar[list[Any]] = [Entry()]
            updates: ClassVar[list[Any]] = []
            deletes: ClassVar[list[Any]] = []

            def describe_changes(self, type_name: str) -> list[ResourceChange]:
                raise RuntimeError("SENTINEL-in-message")

        with caplog.at_level("DEBUG"):
            changes = describe(Diff(), "x")
        assert [c.name for c in changes] == ["plain"]
        assert "SENTINEL" not in caplog.text
        assert "RuntimeError" in caplog.text

    def test_describe_falls_back_on_a_wrong_return_type(self) -> None:
        class Diff:
            adds: ClassVar[list[Any]] = []
            updates: ClassVar[list[Any]] = []
            deletes: ClassVar[list[Any]] = []

            def describe_changes(self, type_name: str) -> Any:
                return ["not a change"]

        assert describe(Diff(), "x") == []


class TestHasDeferred:
    def test_finds_the_note_in_a_provider_result(self) -> None:
        results = {"p": {"opnsense_direct_plan": {"changes_summary": f"t: {DEFERRED_NOTE}"}}}
        assert has_deferred(results)

    def test_ignores_everything_else(self) -> None:
        assert not has_deferred({"p": {"x_plan": {"changes_summary": "t: 1 to add"}}})
        assert not has_deferred({"p": "text", "q": {"resources": 3}})
        assert not has_deferred(None)
