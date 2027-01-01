"""Kea DHCPv6 high-availability peer manager for OPNsense (#2176).

Manages ``kea.dhcp6.ha_peers``. It behaves as
:class:`~.kea_dhcp4_ha_peers.KeaDHCPv4HAPeerManager` on the ``kea/dhcpv6`` peer grid.
"""

from __future__ import annotations

from typing import ClassVar, override

from ..services.kea_dhcp4_ha import DHCPV6, KeaHAFamily
from ..services.kea_dhcp6_ha import KeaHAPeerV6Service
from .kea_dhcp4_ha_peers import KeaDHCPv4HAPeerManager


class KeaDHCPv6HAPeerManager(KeaDHCPv4HAPeerManager):
    """Manager for ``kea.dhcp6.ha_peers`` operations."""

    FAMILY: ClassVar[KeaHAFamily] = DHCPV6

    @override
    def _service(self, env_name: str, provider_name: str) -> KeaHAPeerV6Service:
        return KeaHAPeerV6Service.from_environment(env_name, provider_name, self.config_dir)
