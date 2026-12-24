"""OPNsense major upgrade logic (#2107): refusals, ordering, the upgrader, wait loop."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest

from infrafoundry.core.exceptions import APIError, AuthenticationError
from infrafoundry.providers.opnsense.components.major_upgrade import (
    FirewallTarget,
    MajorUpgradeError,
    OPNsenseMajorUpgrader,
    check_firewall,
    ha_refusal,
    upgrade_order,
)
from infrafoundry.providers.opnsense.services.system_firmware import (
    SystemFirmwareService,
    version_series,
)
from tests.helpers.opnsense_upgrade import (
    HA_PAIR,
    TIME_PATH,
    FakeBox,
    env_config,
    firewall_entry,
    services_for,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 7, 1, 10, 30, 5, tzinfo=UTC)
SNAP = "infrafoundry-pre-26_7-20260701T103005Z"


@pytest.fixture(autouse=True)
def _no_sleep() -> Any:
    with patch(TIME_PATH) as fake_time:
        fake_time.monotonic.return_value = 0.0
        yield fake_time


@pytest.mark.parametrize(
    ("version", "series"),
    [("26.1.11_10", "26.1"), ("26.7", "26.7"), (" 26.7.2 ", "26.7"), ("", ""), ("abc", "")],
)
def test_version_series(version: str, series: str) -> None:
    assert version_series(version) == series


def _service() -> SystemFirmwareService:
    service = SystemFirmwareService(MagicMock())
    service.system_client = MagicMock()
    service.system_client.get_firmware_settings.return_value = {"firmware": {}}
    return service


def _refusals(status: Any, *, supported: bool = True, no_snapshot: bool = False) -> list[str]:
    return _service().major_upgrade_refusals(
        status, "26.7", snapshots_supported=supported, no_snapshot=no_snapshot
    )


def _status(**over: Any) -> dict[str, Any]:
    base = {"status": "upgrade", "upgrade_major_version": "26.7", "all_packages": {}}
    return {**base, **over}


def test_a_ready_box_has_no_refusals() -> None:
    assert _refusals(_status()) == []


def test_status_error_is_the_only_refusal() -> None:
    reasons = _refusals({"status": "error", "status_msg": "no route"})
    assert len(reasons) == 1 and "no route" in reasons[0]


def test_minor_update_pending_is_refused_with_advice() -> None:
    reasons = _refusals(_status(status="update"))
    assert any("minor update first" in r for r in reasons)


def test_no_offer_is_refused() -> None:
    reasons = _refusals(_status(status="none", upgrade_major_version=""))
    assert any("offers no major upgrade" in r for r in reasons)


def test_other_series_is_refused() -> None:
    reasons = _refusals(_status(upgrade_major_version="26.4"))
    assert any("26.4, not the requested 26.7" in r for r in reasons)


@pytest.mark.parametrize("key", ["needs_reboot"])
def test_pending_reboot_is_refused(key: str) -> None:
    assert any("needs a reboot" in r for r in _refusals(_status(**{key: "1"})))


def test_the_reboot_the_upgrade_itself_needs_is_not_a_refusal() -> None:
    """A box offering a major upgrade reports status_reboot "1"; that is not a pending reboot."""
    status = {
        "needs_reboot": "0",
        "status_reboot": "1",
        "upgrade_needs_reboot": "1",
        "status": "upgrade",
        "upgrade_major_version": "26.7",
        "product_version": "26.1.11_10",
    }
    assert _refusals(status) == []


def test_missing_snapshot_support_is_refused_unless_waived() -> None:
    assert any("snapshots" in r for r in _refusals(_status(), supported=False))
    assert _refusals(_status(), supported=False, no_snapshot=True) == []


def test_all_refusals_are_collected() -> None:
    reasons = _refusals(
        _status(status="update", upgrade_major_version="26.4", needs_reboot="1"), supported=False
    )
    assert len(reasons) == 4


# --- ordering ---------------------------------------------------------------------------


def test_flat_config_is_one_target() -> None:
    cfg = env_config(firewall_entry())
    cfg.provider_settings = {"opnsense": firewall_entry()}
    targets = upgrade_order(cfg)
    assert [(t.name, t.provider_id) for t in targets] == [("opnsense", "opnsense")]
    with pytest.raises(MajorUpgradeError, match="single firewall"):
        upgrade_order(cfg, "fw-a")


def test_ha_backup_comes_before_primary_and_unpaired_last() -> None:
    targets = upgrade_order(env_config(HA_PAIR))
    assert [t.name for t in targets] == ["fw-b", "fw-a", "fw-c"]
    assert [t.provider_id for t in targets] == ["opnsense@fw-b", "opnsense", "opnsense@fw-c"]


def test_firewall_option_limits_the_run_and_rejects_unknown() -> None:
    assert [t.name for t in upgrade_order(env_config(HA_PAIR), "fw-c")] == ["fw-c"]
    with pytest.raises(MajorUpgradeError, match="not declared"):
        upgrade_order(env_config(HA_PAIR), "fw-x")


def test_ha_refusal_applies_only_when_backup_is_not_in_the_run() -> None:
    primary = FirewallTarget("fw-a", "opnsense", ha_backup="fw-b")
    assert ha_refusal(primary, {"fw-a", "fw-b"}, "26.7", lambda name: "26.1") is None
    reason = ha_refusal(primary, {"fw-a"}, "26.7", lambda name: "26.1")
    assert reason is not None and "fw-b" in reason and "26.1" in reason
    assert ha_refusal(primary, {"fw-a"}, "26.7", lambda name: "26.7") is None
    backup = FirewallTarget("fw-b", "opnsense@fw-b", ha_primary="fw-a")
    assert ha_refusal(backup, {"fw-b"}, "26.7", lambda name: "26.1") is None
    unpaired = FirewallTarget("fw-c", "opnsense@fw-c")
    assert ha_refusal(unpaired, {"fw-c"}, "26.7", lambda n: "") is None


# --- check ------------------------------------------------------------------------------


def test_check_firewall_is_read_only_and_reports_state() -> None:
    events: list[str] = []
    box = FakeBox("fw-a", events)
    firmware, snapshots = services_for(box)
    state = check_firewall(
        firmware, snapshots, FirewallTarget("fw-a", "opnsense"), "26.7", no_snapshot=False
    )
    assert (state.version, state.offered, state.snapshots_supported) == ("26.1.11_10", "26.7", True)
    assert state.refusals == []
    assert events == ["fw-a:check"]


def test_check_skips_the_snapshot_probe_when_waived() -> None:
    box = FakeBox("fw-a", [], supported=False)
    firmware, snapshots = services_for(box)
    state = check_firewall(
        firmware, snapshots, FirewallTarget("fw-a", "opnsense"), "26.7", no_snapshot=True
    )
    assert state.refusals == []


def test_check_treats_a_failing_snapshot_probe_as_unsupported() -> None:
    box = FakeBox("fw-a", [])
    firmware, snapshots = services_for(box)
    probe = MagicMock(side_effect=APIError("404", provider="opnsense"))
    box.snapshots_supported = probe  # type: ignore[method-assign]
    state = check_firewall(
        firmware, snapshots, FirewallTarget("fw-a", "opnsense"), "26.7", no_snapshot=False
    )
    assert any("snapshots" in r for r in state.refusals)


# --- upgrader ---------------------------------------------------------------------------


def _upgrader(box: FakeBox, progress: Any = None) -> OPNsenseMajorUpgrader:
    firmware, snapshots = services_for(box)
    return OPNsenseMajorUpgrader(firmware, snapshots, now=lambda: NOW, progress=progress)


def test_upgrade_snapshots_then_upgrades_then_verifies() -> None:
    events: list[str] = []
    box = FakeBox("fw-a", events)
    result = _upgrader(box).upgrade("26.7", resource_types=["firewall.rules"])
    assert events == [f"fw-a:snapshot:{SNAP}", "fw-a:upgrade"]
    assert result.snapshot == SNAP and result.version == "26.7.2"
    assert result.endpoint_errors == []


def test_no_snapshot_skips_the_snapshot_call() -> None:
    events: list[str] = []
    result = _upgrader(FakeBox("fw-a", events)).upgrade("26.7", no_snapshot=True)
    assert events == ["fw-a:upgrade"] and result.snapshot is None


def test_snapshot_failure_stops_before_the_upgrade() -> None:
    events: list[str] = []
    box = FakeBox("fw-a", events, snapshot_listed=False)
    with pytest.raises(MajorUpgradeError) as exc:
        _upgrader(box).upgrade("26.7")
    assert exc.value.step == "snapshot" and exc.value.snapshot is None
    assert "fw-a:upgrade" not in events


def test_rejected_upgrade_names_the_step_and_snapshot() -> None:
    box = FakeBox("fw-a", [], upgrade_rejected=True)
    with pytest.raises(MajorUpgradeError) as exc:
        _upgrader(box).upgrade("26.7")
    assert (exc.value.step, exc.value.snapshot) == ("upgrade", SNAP)


def test_upgrade_that_does_not_reach_the_series_fails() -> None:
    box = FakeBox("fw-a", [], upgrade_works=False)
    with pytest.raises(MajorUpgradeError) as exc:
        _upgrader(box).upgrade("26.7")
    assert exc.value.step == "upgrade" and "does not run a 26.7 release" in str(exc.value)


def test_verify_refuses_a_box_on_the_wrong_series() -> None:
    box = FakeBox("fw-a", [])
    firmware, snapshots = services_for(box)
    with (
        patch.object(firmware, "wait_for_series", return_value="26.7.2"),
        pytest.raises(MajorUpgradeError) as exc,
    ):
        OPNsenseMajorUpgrader(firmware, snapshots, now=lambda: NOW).upgrade("26.7")
    assert exc.value.step == "verify" and "26.1.11_10" in str(exc.value)


def test_endpoint_check_covers_only_the_given_types() -> None:
    box = FakeBox("fw-a", [])
    with patch(
        "infrafoundry.providers.opnsense.components.major_upgrade.check_resource_types"
    ) as check:
        check.return_value = MagicMock(errors=["e1"], warnings=["w1"])
        result = _upgrader(box).upgrade("26.7", resource_types=["firewall.rules"])
    check.assert_called_once_with("26.7.2", ["firewall.rules"])
    assert (result.endpoint_errors, result.endpoint_warnings) == (["e1"], ["w1"])


def test_progress_reports_each_stage() -> None:
    seen: list[str] = []
    _upgrader(FakeBox("fw-a", []), seen.append).upgrade("26.7")
    assert any("snapshot" in m for m in seen) and any("Starting the upgrade" in m for m in seen)


# --- wait_for_version -------------------------------------------------------------------


def _wait_service(versions: list[str]) -> tuple[SystemFirmwareService, MagicMock]:
    service = SystemFirmwareService(MagicMock())
    client = MagicMock()
    client.get_firmware_info.side_effect = [{"product_version": v} for v in versions]
    client.get_upgrade_status.return_value = {"status": "done", "log": ""}
    client.get_firmware_settings.return_value = {"firmware": {}}
    service.system_client = client
    return service, client


def test_wait_for_version_returns_the_matching_version() -> None:
    service, _ = _wait_service(["26.7.2"])
    assert service.wait_for_version(lambda v: v.startswith("26.7"), "x", timeout=10) == "26.7.2"


def test_wait_for_version_survives_reboots_and_errors() -> None:
    service, client = _wait_service(["26.7.2"])
    client.get_upgrade_status.side_effect = [
        {"status": "reboot", "log": ""},
        httpx.ConnectError("down"),
        APIError("502", status_code=502, provider="opnsense"),
        {"status": "done", "log": ""},
    ]
    assert service.wait_for_version(lambda v: v == "26.7.2", "x", timeout=10) == "26.7.2"


def test_wait_for_version_idle_limit_is_configurable() -> None:
    service, client = _wait_service(["26.1"] * 5 + ["26.7.2"])
    assert (
        service.wait_for_version(lambda v: v == "26.7.2", "x", timeout=10, idle_limit=10)
        == "26.7.2"
    )
    service, client = _wait_service(["26.1"] * 5)
    with pytest.raises(APIError, match="does not run x"):
        service.wait_for_version(lambda v: v == "26.7.2", "x", timeout=10, idle_limit=3)
    assert client.get_firmware_info.call_count == 3


def test_wait_for_version_times_out() -> None:
    service, client = _wait_service(["26.1"])
    client.get_upgrade_status.return_value = {"status": "running", "log": "busy"}
    with patch(TIME_PATH) as fake_time:
        fake_time.monotonic.side_effect = [0.0, 1.0, 100.0]
        with pytest.raises(APIError, match="timed out after 10s waiting for x"):
            service.wait_for_version(lambda v: False, "x", timeout=10)


def test_wait_for_version_propagates_authentication_errors() -> None:
    service, client = _wait_service(["26.7"])
    client.get_upgrade_status.side_effect = AuthenticationError("no", provider="opnsense")
    with pytest.raises(AuthenticationError):
        service.wait_for_version(lambda v: True, "x", timeout=10)


def test_start_major_upgrade_raises_on_a_failed_start() -> None:
    service, client = _wait_service([])
    client.upgrade_firmware.return_value = {"status": "failed"}
    with pytest.raises(APIError):
        service.start_major_upgrade()
