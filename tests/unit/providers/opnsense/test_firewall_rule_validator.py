"""Unit tests for ``FirewallRuleValidator``.

Coverage:
    - ``interface``: managed interface-assignments + live overview keys;
      empty allowed when ``state_policy=floating``.
    - ``gateway``: managed ``gateways`` + live system gateways;
      protocol-family heuristic (warning for v4 rule + v6 gateway).
    - ``source_net`` / ``destination_net``: keywords, alias names
      (managed + live), literal IP/CIDR, interface sentinels, unknown
      values warn.
    - Closed-set enums: ``action``, ``direction``, ``ipprotocol``,
      ``state_policy``, ``statetype``.
    - Bool typing on the documented bool fields.
    - Int typing on ``sequence``, ``max``, ``max_src_*``, etc.
    - Description identity-tag forging rejected.
    - Mutex: ``tcpflags_any=true`` + non-empty ``tcpflags1`` /
      ``tcpflags2`` rejected.
"""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.opnsense.validators.context import OPNsenseValidationContext
from infrafoundry.providers.opnsense.validators.firewall_rule_validator import (
    FirewallRuleValidator,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _rule(name: str, **overrides: Any) -> ResourceConfig:
    config: dict[str, Any] = {
        "interface": "lan",
    }
    config.update(overrides)
    return ResourceConfig(name=name, type="firewall.rules", provider="opnsense", config=config)


def _gw(name: str, *, protocol: str = "inet") -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="routing.gateways",
        provider="opnsense",
        config={"interface": "wan", "protocol": protocol, "gateway": "192.0.2.1"},
    )


@pytest.fixture
def report() -> ValidationReport:
    return ValidationReport()


@pytest.fixture
def validator(report: ValidationReport) -> FirewallRuleValidator:
    return FirewallRuleValidator(report)


def _failures(report: ValidationReport, check_name: str) -> list[Any]:
    return [c for c in report.results if c.check_name == check_name and not c.passed]


def _warnings(report: ValidationReport, check_name: str) -> list[Any]:
    return [
        c
        for c in report.results
        if c.check_name == check_name and c.level == ValidationLevel.WARNING
    ]


# ---------------------------------------------------------------------------
# interface
# ---------------------------------------------------------------------------


class TestInterface:
    def test_managed_interface_assignment_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", interface="lan")],
                alias_names=set(),
                interface_assignment_names={"lan"},
                gateway_names=set(),
                existing_interfaces={},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_interface")

    def test_live_interface_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", interface="wan")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"wan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_interface")

    def test_unknown_interface_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", interface="bogus")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"wan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_interface")

    def test_empty_interface_fails_without_floating(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", interface="")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"wan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_interface")

    def test_empty_interface_allowed_with_floating(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", interface="", state_policy="floating")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"wan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_interface")

    def test_non_string_interface_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", interface=42)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"wan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_interface")


# ---------------------------------------------------------------------------
# gateway (cross-ref + protocol heuristic)
# ---------------------------------------------------------------------------


class TestGateway:
    def test_empty_gateway_passes_silently(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # Empty gateway is the default (no policy-based routing) and
        # must not trigger any check at all.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_gateway")

    def test_managed_gateway_ref_accepted(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="my-wan")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names={"my-wan"},
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_gateway")

    def test_live_system_gateway_accepted(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # ``WAN_DHCP`` exists live but isn't declared as a managed gateway.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="WAN_DHCP")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways={"WAN_DHCP"},
            )
        )
        assert not _failures(report, "firewall_rule_ok_gateway")

    def test_unknown_gateway_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", gateway="bogus-gw")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names={"my-wan"},
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways={"WAN_DHCP"},
            )
        )
        assert _failures(report, "firewall_rule_bad_gateway")

    def test_non_string_gateway_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", gateway=42)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_gateway")

    def test_protocol_mismatch_v4_rule_v6_managed_gateway_warns(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # ipprotocol=inet (default) + managed gateway with protocol=inet6
        # is a soft warning, not an error.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="my-wan6")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names={"my-wan6"},
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
                managed_gateways=[_gw("my-wan6", protocol="inet6")],
            )
        )
        assert _warnings(report, "firewall_rule_ok_gateway_protocol")

    def test_protocol_match_v4_rule_v4_managed_gateway_no_warning(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="my-wan", ipprotocol="inet")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names={"my-wan"},
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
                managed_gateways=[_gw("my-wan", protocol="inet")],
            )
        )
        assert not _warnings(report, "firewall_rule_ok_gateway_protocol")

    def test_protocol_inet46_disables_heuristic(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # ``inet46`` must short-circuit the protocol-match heuristic
        # (rule applies to both families, so v6 gateway is fine).
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="my-wan6", ipprotocol="inet46")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names={"my-wan6"},
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
                managed_gateways=[_gw("my-wan6", protocol="inet6")],
            )
        )
        assert not _warnings(report, "firewall_rule_ok_gateway_protocol")

    def test_protocol_heuristic_uses_trailing_6_for_live_gateway(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # For live-only gateways, the heuristic falls back to ``endswith("6")``.
        # ipprotocol=inet + ``WAN_DHCP6`` should warn.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="WAN_DHCP6", ipprotocol="inet")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways={"WAN_DHCP6"},
            )
        )
        assert _warnings(report, "firewall_rule_ok_gateway_protocol")


# ---------------------------------------------------------------------------
# Description identity-tag collision
# ---------------------------------------------------------------------------


class TestDescriptionIdentityTag:
    def test_operator_set_identity_tag_rejected(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("evil", description="forged [infrafoundry:other]")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_evil_description")

    def test_normal_description_passes(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", description="LAN allow rule")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_description")

    def test_non_string_description_rejected(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", description=123)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_description")


# ---------------------------------------------------------------------------
# net references
# ---------------------------------------------------------------------------


class TestNetReferences:
    def test_keyword_resolves_silently(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="any", destination_net="any")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")
        assert not _failures(report, "firewall_rule_ok_destination_net")

    def test_managed_alias_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="lan_subnets")],
                alias_names={"lan_subnets"},
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")

    def test_live_alias_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="existing_alias")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={"existing_alias": {"name": "existing_alias"}},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")

    def test_literal_ipv4_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="198.51.100.1")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")

    def test_literal_cidr_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", destination_net="198.51.100.0/24")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_destination_net")

    def test_literal_ipv6_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="fd00::1")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")

    def test_iface_sentinel_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # ``lannet`` / ``wanip`` / ``(self)`` are accepted as interface
        # sentinels via shape check.
        for value in ("lannet", "opt1net", "(self)"):
            sub_report = ValidationReport()
            sub_validator = FirewallRuleValidator(sub_report)
            sub_validator.validate(
                OPNsenseValidationContext(
                    firewall_rules=[_rule("ok", source_net=value)],
                    alias_names=set(),
                    interface_assignment_names=set(),
                    gateway_names=set(),
                    existing_interfaces={"lan": {}},
                    existing_aliases={},
                    existing_gateways=set(),
                )
            )
            assert not _failures(sub_report, "firewall_rule_ok_source_net")

    def test_unknown_net_value_warns(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="bogus_value")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        # Soft warning — not an ERROR.
        assert _warnings(report, "firewall_rule_ok_source_net")

    def test_empty_net_passes_silently(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # Empty string defaults to ``"any"`` in the parser; the validator
        # must not flag it as an error.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")

    def test_non_string_net_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", source_net=42)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_source_net")


# ---------------------------------------------------------------------------
# Closed-set enums
# ---------------------------------------------------------------------------


class TestEnumChecks:
    def test_invalid_action_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", action="drop")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_action")

    def test_valid_actions_pass(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        for value in ("pass", "block", "reject"):
            sub_report = ValidationReport()
            sub_validator = FirewallRuleValidator(sub_report)
            sub_validator.validate(
                OPNsenseValidationContext(
                    firewall_rules=[_rule("ok", action=value)],
                    alias_names=set(),
                    interface_assignment_names=set(),
                    gateway_names=set(),
                    existing_interfaces={"lan": {}},
                    existing_aliases={},
                    existing_gateways=set(),
                )
            )
            assert not _failures(sub_report, "firewall_rule_ok_action")

    def test_invalid_direction_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", direction="diagonal")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_direction")

    def test_valid_directions_pass(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        for value in ("in", "out", "any"):
            sub_report = ValidationReport()
            sub_validator = FirewallRuleValidator(sub_report)
            sub_validator.validate(
                OPNsenseValidationContext(
                    firewall_rules=[_rule("ok", direction=value)],
                    alias_names=set(),
                    interface_assignment_names=set(),
                    gateway_names=set(),
                    existing_interfaces={"lan": {}},
                    existing_aliases={},
                    existing_gateways=set(),
                )
            )
            assert not _failures(sub_report, "firewall_rule_ok_direction")

    def test_invalid_ipprotocol_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", ipprotocol="ipv7")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_ipprotocol")

    def test_valid_ipprotocols_pass(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        for value in ("inet", "inet6", "inet46"):
            sub_report = ValidationReport()
            sub_validator = FirewallRuleValidator(sub_report)
            sub_validator.validate(
                OPNsenseValidationContext(
                    firewall_rules=[_rule("ok", ipprotocol=value)],
                    alias_names=set(),
                    interface_assignment_names=set(),
                    gateway_names=set(),
                    existing_interfaces={"lan": {}},
                    existing_aliases={},
                    existing_gateways=set(),
                )
            )
            assert not _failures(sub_report, "firewall_rule_ok_ipprotocol")

    def test_invalid_state_policy_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", state_policy="freestyle")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_state_policy")

    def test_valid_state_policies_pass(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        for value in ("", "default", "if-bound", "floating"):
            sub_report = ValidationReport()
            sub_validator = FirewallRuleValidator(sub_report)
            sub_validator.validate(
                OPNsenseValidationContext(
                    firewall_rules=[_rule("ok", state_policy=value)],
                    alias_names=set(),
                    interface_assignment_names=set(),
                    gateway_names=set(),
                    existing_interfaces={"lan": {}},
                    existing_aliases={},
                    existing_gateways=set(),
                )
            )
            assert not _failures(sub_report, "firewall_rule_ok_state_policy")

    def test_invalid_statetype_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", statetype="frozen")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_statetype")

    def test_valid_statetypes_pass(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        for value in ("", "keep state", "sloppy state", "modulate state", "synproxy state", "none"):
            sub_report = ValidationReport()
            sub_validator = FirewallRuleValidator(sub_report)
            sub_validator.validate(
                OPNsenseValidationContext(
                    firewall_rules=[_rule("ok", statetype=value)],
                    alias_names=set(),
                    interface_assignment_names=set(),
                    gateway_names=set(),
                    existing_interfaces={"lan": {}},
                    existing_aliases={},
                    existing_gateways=set(),
                )
            )
            assert not _failures(sub_report, "firewall_rule_ok_statetype")


# ---------------------------------------------------------------------------
# Bool typing
# ---------------------------------------------------------------------------


class TestBoolTypeChecks:
    @pytest.mark.parametrize(
        "field_name",
        [
            "lock",
            "log",
            "enabled",
            "quick",
            "interfacenot",
            "source_not",
            "destination_not",
            "disablereplyto",
            "tcpflags_any",
            "nopfsync",
            "nosync",
            "allowopts",
        ],
    )
    def test_field_must_be_bool(self, field_name: str) -> None:
        local_report = ValidationReport()
        local_validator = FirewallRuleValidator(local_report)
        local_validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", **{field_name: "yes"})],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(local_report, f"firewall_rule_bad_{field_name}")


# ---------------------------------------------------------------------------
# Int typing (sequence + max_*)
# ---------------------------------------------------------------------------


class TestIntTypeChecks:
    def test_sequence_must_be_int(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", sequence="not-int")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_sequence")

    def test_sequence_int_passes(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", sequence=200)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_sequence")

    @pytest.mark.parametrize(
        "field_name",
        [
            "max",
            "max_src_conn",
            "max_src_conn_rate",
            "max_src_conn_rates",
            "max_src_nodes",
            "max_src_states",
            "statetimeout",
            "adaptivestart",
            "adaptiveend",
        ],
    )
    def test_int_field_must_be_int_or_empty(self, field_name: str) -> None:
        local_report = ValidationReport()
        local_validator = FirewallRuleValidator(local_report)
        local_validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", **{field_name: "not-an-int"})],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(local_report, f"firewall_rule_bad_{field_name}")

    def test_int_field_empty_string_passes(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # Empty is the operator's way to say "omit"; must not error.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", max="", max_src_conn="")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_max")
        assert not _failures(report, "firewall_rule_ok_max_src_conn")

    def test_int_field_bool_rejected(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # ``bool`` is a subclass of ``int`` in Python — the validator
        # must explicitly reject it.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", max_src_conn=True)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_max_src_conn")

    def test_int_field_string_int_passes(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # OPNsense accepts decimal strings; the validator does too.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", max_src_conn="100")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_max_src_conn")


# ---------------------------------------------------------------------------
# tcpflags mutex
# ---------------------------------------------------------------------------


class TestTcpFlagsMutex:
    def test_tcpflags_any_with_tcpflags1_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", tcpflags_any=True, tcpflags1="syn")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_tcpflags_mutex")

    def test_tcpflags_any_with_tcpflags2_fails(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", tcpflags_any=True, tcpflags2="ack")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert _failures(report, "firewall_rule_bad_tcpflags_mutex")

    def test_tcpflags_any_alone_passes(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", tcpflags_any=True)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_tcpflags_mutex")

    def test_tcpflags1_without_tcpflags_any_passes(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", tcpflags1="syn,ack")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert not _failures(report, "firewall_rule_ok_tcpflags_mutex")


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_empty_list_no_failures(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert report.results == []

    def test_multiple_rules_all_validated(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[
                    _rule("a"),
                    _rule("b"),
                    _rule("c"),
                ],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        # Each rule produces an ``_interface`` check (passing or failing).
        names = {c.check_name for c in report.results if c.check_name.endswith("_interface")}
        assert "firewall_rule_a_interface" in names
        assert "firewall_rule_b_interface" in names
        assert "firewall_rule_c_interface" in names

    def test_managed_gateways_default_none_does_not_crash(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # ``managed_gateways`` is keyword-optional. Omitting it must not
        # crash the validator.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="WAN_DHCP")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways={"WAN_DHCP"},
            )
        )
        assert not _failures(report, "firewall_rule_ok_gateway")


# ---------------------------------------------------------------------------
# Dotted-path cross-references (#793) — forward-compat
# ---------------------------------------------------------------------------


class TestDottedPathXRefs:
    """Forward-compat tests for the dotted-path resolver. Bare-name
    behaviour (``index=None``) is unchanged — covered by the test
    classes above. These tests confirm the new dotted forms are
    accepted when an ``index`` is supplied."""

    def test_cross_plugin_absolute_alias_in_source_net_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        from infrafoundry.providers.opnsense.validators._xref import build_xref_index

        admins = ResourceConfig(
            name="admins",
            type="firewall.aliases",
            provider="opnsense",
            config={"type": "host"},
        )
        index = build_xref_index([admins])
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="firewall.aliases.admins")],
                alias_names={"admins"},
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
                index=index,
            )
        )
        # No warning surfaced for the dotted alias.
        assert not [c for c in report.results if c.check_name == "firewall_rule_ok_source_net"]

    def test_in_plugin_relative_alias_in_destination_net_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        from infrafoundry.providers.opnsense.validators._xref import build_xref_index

        admins = ResourceConfig(
            name="admins",
            type="firewall.aliases",
            provider="opnsense",
            config={"type": "host"},
        )
        index = build_xref_index([admins])
        # Rule type ``firewall.rules`` → current_plugin="firewall" →
        # ``aliases.admins`` resolves to ``firewall.aliases.admins``.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", destination_net="aliases.admins")],
                alias_names={"admins"},
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
                index=index,
            )
        )
        assert not [c for c in report.results if c.check_name == "firewall_rule_ok_destination_net"]

    def test_cross_plugin_absolute_gateway_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        from infrafoundry.providers.opnsense.validators._xref import build_xref_index

        gw = _gw("WAN_GW", protocol="inet")
        index = build_xref_index([gw])
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="routing.gateways.WAN_GW")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names={"WAN_GW"},
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
                managed_gateways=[gw],
                index=index,
            )
        )
        assert not _failures(report, "firewall_rule_ok_gateway")

    def test_cross_plugin_absolute_interface_resolves(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        from infrafoundry.providers.opnsense.validators._xref import build_xref_index

        iface = ResourceConfig(
            name="lan",
            type="interfaces.assignments",
            provider="opnsense",
            config={"name": "lan"},
        )
        index = build_xref_index([iface])
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", interface="interfaces.assignments.lan")],
                alias_names=set(),
                interface_assignment_names={"lan"},
                gateway_names=set(),
                existing_interfaces={},
                existing_aliases={},
                existing_gateways=set(),
                index=index,
            )
        )
        assert not _failures(report, "firewall_rule_ok_interface")

    def test_index_none_preserves_legacy_behaviour(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        # Bare-name lookup still works without ``index``.
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", gateway="WAN_DHCP")],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways={"WAN_DHCP"},
            )
        )
        assert not _failures(report, "firewall_rule_ok_gateway")


# ---------------------------------------------------------------------------
# interface net keywords (#1598)
# ---------------------------------------------------------------------------


class TestInterfaceNetKeywords:
    def test_managed_interface_keyword_accepted(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="opt1")],
                interface_assignment_names={"opt1"},
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")

    def test_live_interface_identifier_accepted(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        row = {"identifier": "opt3", "device": "em2"}
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", destination_net="opt3")],
                existing_interfaces={"opt3": row, "em2": row},
            )
        )
        assert not _failures(report, "firewall_rule_ok_destination_net")

    def test_live_option_keyword_accepted(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("ok", source_net="lo0")],
                existing_net_keywords={"lo0"},
            )
        )
        assert not _failures(report, "firewall_rule_ok_source_net")

    def test_unknown_interface_keyword_warns(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule("bad", source_net="opt99")],
                interface_assignment_names={"opt1"},
            )
        )
        assert _warnings(report, "firewall_rule_bad_source_net")


class TestResourceName:
    """The name is written into the identity tag, so it must match ``[a-z0-9-]+`` (#2044)."""

    def _validate(self, validator: FirewallRuleValidator, name: str) -> None:
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[_rule(name)],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )

    @pytest.mark.parametrize("name", ["Allow_DNS", "allow_dns", "allow dns"])
    def test_invalid_name_is_an_error(
        self, validator: FirewallRuleValidator, report: ValidationReport, name: str
    ) -> None:
        self._validate(validator, name)
        failures = _failures(report, f"firewall_rule_{name}_name")
        assert len(failures) == 1
        assert failures[0].level == ValidationLevel.ERROR
        assert "[a-z0-9-]+" in failures[0].message

    def test_invalid_name_with_a_description_is_reported_too(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        rule = _rule("Allow_DNS")
        rule.config["description"] = "DNS from the LAN"
        validator.validate(
            OPNsenseValidationContext(
                firewall_rules=[rule],
                alias_names=set(),
                interface_assignment_names=set(),
                gateway_names=set(),
                existing_interfaces={"lan": {}},
                existing_aliases={},
                existing_gateways=set(),
            )
        )
        assert len(_failures(report, "firewall_rule_Allow_DNS_name")) == 1

    def test_valid_name_passes(
        self, validator: FirewallRuleValidator, report: ValidationReport
    ) -> None:
        self._validate(validator, "allow-dns-2")
        assert not [c for c in report.results if c.check_name.endswith("_name") and not c.passed]
