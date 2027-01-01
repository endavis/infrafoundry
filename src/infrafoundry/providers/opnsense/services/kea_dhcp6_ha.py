"""Kea DHCPv6 high-availability services for OPNsense direct-API operations (#2176).

The behaviour is the DHCPv4 one in :mod:`.kea_dhcp4_ha`, on the ``kea/dhcpv6`` controller.
"""

from __future__ import annotations

from typing import ClassVar

from .kea_dhcp4_ha import DHCPV6, KeaHAFamily, KeaHAPeerService, KeaHASettingsService

__all__ = ["KeaHAPeerV6Service", "KeaHASettingsV6Service"]


class KeaHASettingsV6Service(KeaHASettingsService):
    """Service for the ``dhcpv6.ha`` settings singleton."""

    FAMILY: ClassVar[KeaHAFamily] = DHCPV6


class KeaHAPeerV6Service(KeaHAPeerService):
    """Service for HA peers via ``kea/dhcpv6/*Peer``."""

    FAMILY: ClassVar[KeaHAFamily] = DHCPV6
