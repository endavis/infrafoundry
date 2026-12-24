"""A fake OPNsense box and fake environment for the major upgrade tests (#2107)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from infrafoundry.providers.opnsense.services.snapshots import SnapshotService
from infrafoundry.providers.opnsense.services.system_firmware import SystemFirmwareService

TIME_PATH = "infrafoundry.providers.opnsense.services.system_firmware.time"


class FakeBox:
    """Stands in for ``SystemClient``: one firewall that can be upgraded.

    Every call is appended to ``events`` as ``<name>:<call>``, so a test can assert the
    order across several boxes.
    """

    def __init__(
        self,
        name: str,
        events: list[str],
        *,
        version: str = "26.1.11_10",
        target_version: str = "26.7.2",
        state: str = "upgrade",
        offered: str = "26.7",
        reboot: str = "0",
        status_reboot: str = "0",
        supported: Any = True,
        snapshot_listed: bool = True,
        upgrade_works: bool = True,
        upgrade_rejected: bool = False,
    ) -> None:
        self.name = name
        self.events = events
        self.version = version
        self.target_version = target_version
        self.state = state
        self.offered = offered
        self.reboot = reboot
        self.status_reboot = status_reboot
        self.supported = supported
        self.snapshot_listed = snapshot_listed
        self.upgrade_works = upgrade_works
        self.upgrade_rejected = upgrade_rejected
        self.snapshots: list[str] = []
        self._running = 0

    def _log(self, call: str) -> None:
        self.events.append(f"{self.name}:{call}")

    def check_firmware(self) -> dict[str, Any]:
        self._log("check")
        return {"status": "ok"}

    def get_upgrade_status(self) -> dict[str, Any]:
        if self._running > 0:
            self._running -= 1
            if self._running == 0 and self.upgrade_works:
                self.version = self.target_version
            return {"status": "running", "log": "installing"}
        return {"status": "done", "log": ""}

    def get_firmware_status(self) -> dict[str, Any]:
        return {
            "status": self.state,
            "product_version": self.version,
            "upgrade_major_version": self.offered,
            "needs_reboot": self.reboot,
            "status_reboot": self.status_reboot,
            "all_packages": {},
        }

    def get_firmware_info(self) -> dict[str, Any]:
        return {"product_version": self.version, "plugin": []}

    def get_firmware_settings(self) -> dict[str, Any]:
        return {"firmware": {}}

    def upgrade_firmware(self) -> dict[str, Any]:
        self._log("upgrade")
        if self.upgrade_rejected:
            return {"status": "failed"}
        self._running = 2
        return {"status": "ok"}

    def snapshots_supported(self) -> dict[str, Any]:
        return {} if self.supported is None else {"supported": self.supported}

    def add_snapshot(self, name: str) -> dict[str, Any]:
        self._log(f"snapshot:{name}")
        if self.snapshot_listed:
            self.snapshots.append(name)
        return {"result": "saved"}

    def search_snapshots(self) -> dict[str, Any]:
        return {"rows": [{"name": n} for n in self.snapshots]}


def services_for(box: FakeBox) -> tuple[SystemFirmwareService, SnapshotService]:
    """Build the real services over a fake box."""
    firmware = SystemFirmwareService(MagicMock())
    firmware.system_client = box  # type: ignore[assignment]
    snapshots = SnapshotService(MagicMock())
    snapshots.system_client = box  # type: ignore[assignment]
    return firmware, snapshots


def env_config(settings: dict[str, Any]) -> Any:
    """Return an environment config exposing ``opnsense`` provider settings."""
    return SimpleNamespace(
        provider_settings={"opnsense": settings},
        get_provider_settings=lambda name: {"opnsense": settings}.get(name),
    )


def firewall_entry(**extra: Any) -> dict[str, Any]:
    """One firewall entry with placeholder credentials."""
    return {"api_url": "https://fw.example.com", "api_key": "k", "api_secret": "s", **extra}


HA_PAIR: dict[str, Any] = {
    "primary": "fw-a",
    "firewalls": {
        "fw-a": firewall_entry(ha_backup="fw-b"),
        "fw-b": firewall_entry(),
        "fw-c": firewall_entry(),
    },
}
