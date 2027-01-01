"""OpenWrtAnsibleRunner and the ucode modules a run needs (#2143, ADR-0062)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.openwrt.glinet.tailscale import SshOutput
from infrafoundry.providers.openwrt.settings import OpenWrtSettings
from infrafoundry.providers.openwrt.ucode_modules import (
    MISSING_PREFIX,
    MODULE_PROBE,
    OPKG,
    PROBED,
)
from tests.unit.core.runners.test_openwrt_ansible_runner import FakeAnsible, _go, _provider
from tests.unit.providers.openwrt.conftest import fixture_text, lan, printer, web

pytestmark = pytest.mark.unit

ON = OpenWrtSettings(address="192.0.2.2", install_ucode_modules=True)
OFF = OpenWrtSettings(address="192.0.2.2")
KEY = b"k" * 32


class Device:
    """A device lacking ucode modules until ``opkg install`` runs; records every command."""

    def __init__(
        self,
        missing: tuple[str, ...] = ("fs", "uci"),
        *,
        opkg: bool = True,
        ucode: bool = True,
        probe_ok: bool = True,
        install_rc: int = 0,
        log: list[str] | None = None,
    ) -> None:
        self.missing = list(missing)
        self.opkg = opkg
        self.ucode = ucode
        self.probe_ok = probe_ok
        self.install_rc = install_rc
        self.commands: list[str] = []
        self.log = log if log is not None else self.commands

    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
        self.commands.append(command)
        if command != MODULE_PROBE:
            self.log.append(command.split(" ")[1] if command.startswith("opkg") else command)
        if command == MODULE_PROBE:
            if not self.probe_ok:
                return SshOutput(255, "", "ssh did not complete")
            if not self.ucode:
                return SshOutput(0, f"{OPKG}\n" if self.opkg else "")
            lines = [PROBED, *(f"{MISSING_PREFIX}{m}" for m in self.missing)]
            if self.opkg:
                lines.append(OPKG)
            return SshOutput(0, "\n".join(lines) + "\n")
        if command.startswith("opkg install"):
            if self.install_rc != 0:
                return SshOutput(self.install_rc, "", "unknown package")
            self.missing = []
        return SshOutput(0)

    @property
    def installs(self) -> list[str]:
        return [c for c in self.commands if c.startswith("opkg install")]


@pytest.fixture
def device(monkeypatch: pytest.MonkeyPatch) -> Device:
    dev = Device()
    monkeypatch.setattr(OpenWrtProvider, "_ucode_ssh", staticmethod(lambda settings: dev))
    return dev


RESOURCES = [lan(), printer(), web()]


def test_plan_with_the_setting_off_fails_naming_the_packages_and_the_setting(
    tmp_path: Path, device: Device
) -> None:
    fake = FakeAnsible()
    result = _go("plan", _provider(tmp_path), fake, RESOURCES, settings=OFF)
    assert not result["success"]
    assert "ucode-mod-fs, ucode-mod-uci" in result["error"]
    assert "install_ucode_modules: true" in result["error"]
    assert fake.calls == [] and device.installs == []


def test_plan_with_the_setting_on_lists_the_packages_and_installs_nothing(
    tmp_path: Path, device: Device
) -> None:
    fake = FakeAnsible()
    result = _go("plan", _provider(tmp_path), fake, RESOURCES, settings=ON)
    assert result["success"] and result["has_changes"]
    assert result["prerequisites"] == ["ucode-mod-fs", "ucode-mod-uci"]
    assert "install package: ucode-mod-fs" in result["changes_summary"]
    assert "cannot be previewed" in result["changes_summary"]
    assert fake.calls == [] and device.installs == []
    assert device.commands == [MODULE_PROBE]  # read-only


def test_the_fingerprint_is_stable_and_differs_with_the_packages(
    tmp_path: Path, device: Device
) -> None:
    def fingerprint(missing: tuple[str, ...]) -> str:
        device.missing = list(missing)
        out = _go(
            "plan", _provider(tmp_path), FakeAnsible(fixture_text("check_clean")),
            RESOURCES, settings=ON, plan_key=KEY,
        )  # fmt: skip
        return str(out["fingerprint"])

    first = fingerprint(("fs", "uci"))
    assert first == fingerprint(("fs", "uci"))
    assert first != fingerprint(("fs",))
    assert first != fingerprint(())


def test_plan_without_opkg_gives_a_clear_error(tmp_path: Path, device: Device) -> None:
    device.opkg = False
    result = _go("plan", _provider(tmp_path), FakeAnsible(), RESOURCES, settings=ON)
    assert not result["success"]
    assert "no opkg" in result["error"] and "ucode-mod-fs" in result["error"]


def test_apply_with_the_setting_off_fails_before_any_write(tmp_path: Path, device: Device) -> None:
    fake = FakeAnsible(fixture_text("check_changed"), fixture_text("apply_ok"))
    result = _go("apply", _provider(tmp_path), fake, RESOURCES, settings=OFF)
    assert not result["success"]
    assert fake.calls == [] and device.installs == []


class _Traced(FakeAnsible):
    """A FakeAnsible that notes each pass in a shared order list."""

    def __init__(self, order: list[str], *outputs: str) -> None:
        super().__init__(*outputs)
        self.order = order

    def __call__(self, argv: list[str], cwd: Path, env: dict[str, str]) -> Any:
        self.order.append("check" if "--check" in argv else "run")
        return super().__call__(argv, cwd, env)


def test_apply_with_the_setting_on_installs_then_checks_then_runs(
    tmp_path: Path, device: Device
) -> None:
    order: list[str] = []
    device.log = order
    fake = _Traced(order, fixture_text("check_changed"), fixture_text("apply_ok"))
    result = _go("apply", _provider(tmp_path), fake, RESOURCES, settings=ON)
    assert result["success"]
    assert order == ["list-installed", "update", "install", "check", "run"]
    assert device.installs == ["opkg install --nodeps ucode-mod-fs ucode-mod-uci"]


def test_a_management_refusal_after_the_install_stops_before_the_real_run(
    tmp_path: Path, device: Device
) -> None:
    fake = FakeAnsible(fixture_text("check_management"), fixture_text("apply_ok"))
    result = _go("apply", _provider(tmp_path), fake, RESOURCES, settings=ON)
    assert not result["success"] and "management connection" in result["error"]
    assert len(device.installs) == 1
    assert len(fake.calls) == 1 and "--check" in fake.calls[0][0]


def test_a_failed_install_means_ansible_is_never_called(tmp_path: Path, device: Device) -> None:
    device.install_rc = 1
    fake = FakeAnsible(fixture_text("check_changed"), fixture_text("apply_ok"))
    result = _go("apply", _provider(tmp_path), fake, RESOURCES, settings=ON)
    assert not result["success"] and "opkg install exited 1" in result["error"]
    assert fake.calls == []


def test_a_second_apply_installs_again_when_the_packages_disappear(
    tmp_path: Path, device: Device
) -> None:
    for _ in range(2):
        device.missing = ["ubus"]
        fake = FakeAnsible(fixture_text("check_changed"), fixture_text("apply_ok"))
        assert _go("apply", _provider(tmp_path), fake, RESOURCES, settings=ON)["success"]
    assert device.installs == ["opkg install --nodeps ucode-mod-ubus"] * 2


@pytest.mark.parametrize("variant", ["inconclusive", "no-ucode", "healthy"])
def test_an_unreadable_or_clean_probe_runs_the_playbook_as_before(
    tmp_path: Path, device: Device, variant: str
) -> None:
    if variant == "inconclusive":
        device.probe_ok = False
    elif variant == "no-ucode":
        device.ucode = False
    else:
        device.missing = []
    fake = FakeAnsible(fixture_text("check_clean"))
    result = _go("plan", _provider(tmp_path), fake, RESOURCES, settings=OFF)
    assert result["success"] and "prerequisites" not in result
    assert len(fake.calls) == 1


def test_a_run_without_the_generic_block_is_never_probed(
    tmp_path: Path, device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrafoundry.core.runners.openwrt_ansible_runner import OpenWrtAnsibleRunner
    from tests.unit.providers.openwrt.conftest import res

    # The Tailscale version probe is a separate one, and would wait on a real ssh connection.
    monkeypatch.setattr(OpenWrtAnsibleRunner, "_tailscale_plan", lambda *_args: ([], 0))
    only_tailscale = [res("glinet.tailscale", "ts", version="1.2.3")]
    _go("plan", _provider(tmp_path), FakeAnsible(), only_tailscale, settings=OFF)
    assert device.commands == []


def test_drift_fails_with_the_setting_on_and_off(tmp_path: Path, device: Device) -> None:
    for settings in (ON, OFF):
        fake = FakeAnsible(fixture_text("check_clean"))
        result = _go(
            "plan", _provider(tmp_path), fake, RESOURCES,
            settings=settings, add_only=True, read_only=True,
        )  # fmt: skip
        assert not result["success"] and "drift cannot be checked" in result["error"]
        assert fake.calls == [] and device.installs == []


def test_destroy_fails_before_ansible_and_installs_nothing(tmp_path: Path, device: Device) -> None:
    fake = FakeAnsible(fixture_text("apply_ok"))
    result = _go("destroy", _provider(tmp_path), fake, [printer()], settings=ON)
    assert not result["success"] and "infra apply" in result["error"]
    assert fake.calls == [] and device.installs == []


def test_install_prerequisites_reports_success_and_failure(tmp_path: Path, device: Device) -> None:
    from unittest.mock import patch

    from rich.console import Console

    from infrafoundry.core.runners.openwrt_ansible_runner import OpenWrtAnsibleRunner

    runner = OpenWrtAnsibleRunner(Console(quiet=True))
    provider = _provider(tmp_path)
    with patch("infrafoundry.providers.openwrt.load_settings", return_value=ON):
        assert runner.install_prerequisites(provider, ["ucode-mod-fs"]) == {
            "success": True,
            "error": None,
        }
        refused = runner.install_prerequisites(provider, ["dropbear"])
    assert refused["success"] is False and "outside the list" in refused["error"]
