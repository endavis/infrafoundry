"""Specialized validators for OPNsense resources."""

from infrafoundry.providers.opnsense.validators._xref import (
    XRefIndex,
    build_xref_index,
    resolve_xref,
)
from infrafoundry.providers.opnsense.validators.acmeclient_validator import AcmeClientValidator
from infrafoundry.providers.opnsense.validators.alias_validator import AliasValidator
from infrafoundry.providers.opnsense.validators.carp_health_validator import (
    CarpHealthValidator,  # #1393
)
from infrafoundry.providers.opnsense.validators.carp_pair_validator import (
    CarpPairValidator,  # #1450
)
from infrafoundry.providers.opnsense.validators.cron_jobs_validator import CronJobsValidator
from infrafoundry.providers.opnsense.validators.firewall_categories_validator import (
    FirewallCategoryValidator,
)
from infrafoundry.providers.opnsense.validators.firewall_rule_validator import (
    FirewallRuleValidator,
)
from infrafoundry.providers.opnsense.validators.gateway_validator import GatewayValidator
from infrafoundry.providers.opnsense.validators.hasync_validator import (
    HasyncLiveValidator,
    HasyncValidator,
)
from infrafoundry.providers.opnsense.validators.hostdiscovery_validator import (
    HostDiscoveryValidator,
)
from infrafoundry.providers.opnsense.validators.interface_assignment_validator import (
    InterfaceAssignmentValidator,
)
from infrafoundry.providers.opnsense.validators.interfaces_settings_validator import (
    InterfacesSettingsValidator,
)
from infrafoundry.providers.opnsense.validators.kea_ha_validator import KeaHAValidator
from infrafoundry.providers.opnsense.validators.kea_reservation_validator import (
    KeaReservationValidator,
)
from infrafoundry.providers.opnsense.validators.kea_subnet_autocollect_validator import (
    KeaSubnetAutoCollectValidator,
)
from infrafoundry.providers.opnsense.validators.monit_validator import MonitValidator
from infrafoundry.providers.opnsense.validators.nat_rule_validator import NATRuleValidator
from infrafoundry.providers.opnsense.validators.openvpn_instances_validator import (
    OpenVpnInstanceValidator,
)
from infrafoundry.providers.opnsense.validators.openvpn_static_keys_validator import (
    OpenVpnStaticKeyValidator,
)
from infrafoundry.providers.opnsense.validators.radvd_validator import RadvdValidator
from infrafoundry.providers.opnsense.validators.resource_name_validator import (
    ResourceNameValidator,
)
from infrafoundry.providers.opnsense.validators.source_nat_validator import SourceNatValidator
from infrafoundry.providers.opnsense.validators.static_route_validator import (
    StaticRouteValidator,
)
from infrafoundry.providers.opnsense.validators.syslog_settings_validator import (
    SyslogSettingsValidator,
)
from infrafoundry.providers.opnsense.validators.system_auth_validator import (
    SystemGroupValidator,
    SystemUserValidator,
)
from infrafoundry.providers.opnsense.validators.system_firmware_validator import (
    SystemFirmwareValidator,
)
from infrafoundry.providers.opnsense.validators.system_tuning_validator import (
    SystemTuningValidator,
)
from infrafoundry.providers.opnsense.validators.system_watchdog_validator import (
    SystemWatchdogValidator,
)
from infrafoundry.providers.opnsense.validators.tailscale_validator import TailscaleValidator
from infrafoundry.providers.opnsense.validators.trust_validator import TrustValidator
from infrafoundry.providers.opnsense.validators.unbound_advanced_validator import (
    UnboundAdvancedValidator,
)
from infrafoundry.providers.opnsense.validators.unbound_forward_validator import (
    UnboundForwardValidator,
)
from infrafoundry.providers.opnsense.validators.unbound_host_alias_validator import (
    UnboundHostAliasValidator,
)
from infrafoundry.providers.opnsense.validators.unbound_host_override_validator import (
    UnboundHostOverrideValidator,
)
from infrafoundry.providers.opnsense.validators.unbound_settings_validator import (
    UnboundSettingsValidator,
)
from infrafoundry.providers.opnsense.validators.unbound_validator import UnboundValidator
from infrafoundry.providers.opnsense.validators.virtual_ip_topology_validator import (
    VirtualIPTopologyValidator,  # #1391
)
from infrafoundry.providers.opnsense.validators.virtual_ip_validator import VirtualIPValidator
from infrafoundry.providers.opnsense.validators.vlan_validator import (
    VLANDeviceNameValidator,
    VLANValidator,
)

__all__ = [
    "AcmeClientValidator",
    "AliasValidator",
    "CarpHealthValidator",  # #1393
    "CarpPairValidator",  # #1450
    "CronJobsValidator",
    "FirewallCategoryValidator",
    "FirewallRuleValidator",
    "GatewayValidator",
    "HasyncLiveValidator",  # #1389
    "HasyncValidator",  # #1389
    "HostDiscoveryValidator",
    "InterfaceAssignmentValidator",
    "InterfacesSettingsValidator",
    "KeaHAValidator",
    "KeaReservationValidator",
    "KeaSubnetAutoCollectValidator",  # #1432
    "MonitValidator",  # #791
    "NATRuleValidator",
    "OpenVpnInstanceValidator",
    "OpenVpnStaticKeyValidator",
    "RadvdValidator",
    "ResourceNameValidator",
    "SourceNatValidator",  # #1333
    "StaticRouteValidator",
    "SyslogSettingsValidator",  # #804
    "SystemFirmwareValidator",
    "SystemGroupValidator",
    "SystemTuningValidator",
    "SystemUserValidator",
    "SystemWatchdogValidator",
    "TailscaleValidator",
    "TrustValidator",
    "UnboundAdvancedValidator",
    "UnboundForwardValidator",
    "UnboundHostAliasValidator",
    "UnboundHostOverrideValidator",
    "UnboundSettingsValidator",
    "UnboundValidator",
    "VLANDeviceNameValidator",
    "VLANValidator",
    "VirtualIPTopologyValidator",  # #1391
    "VirtualIPValidator",
    "XRefIndex",
    "build_xref_index",
    "resolve_xref",
]
