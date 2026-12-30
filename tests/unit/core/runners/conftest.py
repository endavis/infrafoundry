"""Keeps the OpenWrt runner tests off the network.

The provider probes the device over ssh for the ucode modules (#2143). Every test in this
directory gets a device where all of them load, unless it installs its own transport.
"""

from collections.abc import Iterator
from typing import Any

import pytest

from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.openwrt.glinet.tailscale import SshOutput
from infrafoundry.providers.openwrt.ucode_modules import MODULE_PROBE, OPKG, PROBED


class HealthyUcodeSsh:
    """Answers the module probe with every module loading and ``opkg`` present."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60.0) -> SshOutput:
        """Record the command; the probe sees a healthy device."""
        self.commands.append(command)
        if command == MODULE_PROBE:
            return SshOutput(0, f"{PROBED}\n{OPKG}\n")
        return SshOutput(0)


@pytest.fixture(autouse=True)
def healthy_ucode_modules(monkeypatch: pytest.MonkeyPatch) -> Iterator[HealthyUcodeSsh]:
    """Make ``OpenWrtProvider._ucode_ssh`` return a device where every module loads."""
    ssh = HealthyUcodeSsh()

    def factory(settings: Any) -> HealthyUcodeSsh:
        return ssh

    monkeypatch.setattr(OpenWrtProvider, "_ucode_ssh", staticmethod(factory))
    yield ssh
