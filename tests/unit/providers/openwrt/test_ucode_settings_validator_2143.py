"""The ``install_ucode_modules`` setting and the doctor's module check (#2143)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers.openwrt.devices import device_settings
from infrafoundry.providers.openwrt.settings import (
    OpenWrtSettings,
    OpenWrtSettingsError,
    settings_from_mapping,
)
from infrafoundry.providers.openwrt.ucode_modules import MISSING_PREFIX, OPKG, PROBED
from infrafoundry.providers.openwrt.validator import PROBE_COMMAND, UCODE_OK, OpenWrtValidator

from .conftest import lan, make_env, res

LISTING = '\'uci\' @1a2b3c4d\n"apply":{"rollback":1}\n"confirm":{}\n"rollback":{}\n'


def test_the_setting_defaults_to_false() -> None:
    assert settings_from_mapping({"address": "192.0.2.2"}).install_ucode_modules is False


def test_the_setting_can_be_turned_on() -> None:
    raw = {"address": "192.0.2.2", "install_ucode_modules": True}
    assert settings_from_mapping(raw).install_ucode_modules is True


@pytest.mark.parametrize("value", ["yes", 1, None, "true"])
def test_a_non_boolean_is_rejected_naming_the_key(value: Any) -> None:
    with pytest.raises(OpenWrtSettingsError, match="install_ucode_modules must be true or false"):
        settings_from_mapping({"address": "192.0.2.2", "install_ucode_modules": value})


def test_a_device_entry_overrides_the_shared_value() -> None:
    raw: dict[str, Any] = {
        "install_ucode_modules": True,
        "primary": "office",
        "devices": {"office": {"address": "192.0.2.2"}, "lab": {"address": "192.0.2.3"}},
    }
    merged = device_settings(raw, "openwrt")
    assert merged is not None
    assert settings_from_mapping(merged).install_ucode_modules is True
    raw["devices"]["lab"]["install_ucode_modules"] = False
    lab = device_settings(raw, "openwrt@lab")
    assert lab is not None
    assert settings_from_mapping(lab).install_ucode_modules is False


def _doctor(stdout: str, *, setting: bool = False, resources: Any = None) -> dict[str, str]:
    report = ValidationReport()
    validator = OpenWrtValidator(
        make_env({"address": "192.0.2.2"}),
        report,
        Path("."),
        run=lambda argv: subprocess.CompletedProcess([], 0, stdout, ""),
        which=lambda _n: "/usr/bin/ansible-playbook",
        collections_lookup=lambda: {"community.openwrt": "1.11.0"},
    )
    settings = OpenWrtSettings(address="192.0.2.2", install_ucode_modules=setting)
    with patch("infrafoundry.providers.openwrt.validator.load_settings", return_value=settings):
        validator.validate_connectivity([lan()] if resources is None else resources)
    return {r.check_name: r.message for r in report.results if not r.passed}


def test_the_doctor_probe_includes_the_module_probe() -> None:
    assert PROBE_COMMAND.startswith("ubus -v list uci;")
    assert "ucode -e" in PROBE_COMMAND


def test_doctor_names_exactly_the_missing_packages() -> None:
    out = LISTING + f"{UCODE_OK}\n{PROBED}\n{MISSING_PREFIX}uci\n{MISSING_PREFIX}ubus\n{OPKG}\n"
    failed = _doctor(out)
    assert "ucode-mod-uci, ucode-mod-ubus" in failed["openwrt_ucode"]
    assert "ucode-mod-fs" not in failed["openwrt_ucode"]
    assert "install_ucode_modules: true" in failed["openwrt_ucode"]


def test_doctor_says_apply_installs_them_when_the_setting_is_on() -> None:
    out = LISTING + f"{UCODE_OK}\n{PROBED}\n{MISSING_PREFIX}fs\n{OPKG}\n"
    assert "infra apply installs them" in _doctor(out, setting=True)["openwrt_ucode"]


def test_doctor_says_to_install_by_hand_without_opkg() -> None:
    out = LISTING + f"{UCODE_OK}\n{PROBED}\n{MISSING_PREFIX}fs\n"
    assert "install them by hand" in _doctor(out)["openwrt_ucode"]


def test_doctor_passes_when_every_module_loads() -> None:
    assert _doctor(LISTING + f"{UCODE_OK}\n{PROBED}\n{OPKG}\n") == {}


def test_doctor_is_unchanged_without_ucode() -> None:
    failed = _doctor(LISTING + f"{MISSING_PREFIX}fs\n")
    assert failed["openwrt_ucode"].startswith("/usr/bin/ucode is missing")


def test_doctor_reports_no_modules_when_the_probe_could_not_run_ucode() -> None:
    assert _doctor(LISTING + f"{UCODE_OK}\n") == {}


def test_doctor_skips_the_module_check_for_a_run_without_the_generic_block() -> None:
    out = LISTING + f"{PROBED}\n{MISSING_PREFIX}fs\n"
    failed = _doctor(out, resources=[res("glinet.tailscale", "ts")])
    assert "openwrt_ucode" not in failed
