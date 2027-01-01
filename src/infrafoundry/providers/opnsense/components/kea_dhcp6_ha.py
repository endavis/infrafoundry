"""Kea DHCPv6 high-availability settings manager for OPNsense (#2176).

Manager for the ``kea.dhcp6.ha`` singleton. It behaves as
:class:`~.kea_dhcp4_ha.KeaDHCPv4HAManager` on the ``dhcpv6.ha`` section and shares the
``kea_reconfigure`` finalization hook.
"""

from __future__ import annotations

from typing import ClassVar, override

from ..services.kea_dhcp4_ha import DHCPV6, KeaHAFamily
from ..services.kea_dhcp6_ha import KeaHASettingsV6Service
from .kea_dhcp4_ha import KeaDHCPv4HAManager


class KeaDHCPv6HAManager(KeaDHCPv4HAManager):
    """Manager for the Kea DHCPv6 HA settings singleton."""

    FAMILY: ClassVar[KeaHAFamily] = DHCPV6

    @override
    def _service(self, env_name: str, provider_name: str) -> KeaHASettingsV6Service:
        return KeaHASettingsV6Service.from_environment(env_name, provider_name, self.config_dir)
