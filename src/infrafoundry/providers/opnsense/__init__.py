"""OPNsense provider for InfraFoundry."""

import base64
import logging
import time
import warnings
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
from typing import Any, ClassVar, Self, TypedDict, override

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_instances import qualified_provider_id
from infrafoundry.core.provider_mixins import (
    ResourceGrouperMixin,
    TemplateRendererMixin,
    TerraformGeneratorMixin,
)
from infrafoundry.core.validation import ValidationReport
from infrafoundry.core.validation_helpers import resolved_env_or_report

from . import endpoints
from .firewalls import (
    allows_env_override,
    firewall_label,
    firewall_settings,
    ha_primary_name,
)
from .ha_sync_scope import HaSyncScope, ha_primary_provider_ids, ha_sync_scope
from .validator import OPNsenseValidator
from .validators._xref import build_xref_index
from .validators.virtual_ip_topology_validator import declared_carp_vips

logger = logging.getLogger(__name__)


class _CarpVipKwargs(TypedDict, total=False):
    """Optional validator argument (#2182)."""

    ha_primary_carp_vips: set[tuple[str, int]]


class _ExtractorAdapter:
    """Adapter that satisfies the :class:`Extractor` Protocol.

    Binds a component manager class to a ``config_dir`` and forwards
    ``extract(env_name, **kwargs)`` calls to ``manager.migrate(...)`` on a
    fresh manager instance. Implemented as a class rather than a closure so
    that ``repr()`` is informative and instances can be pickled by tests.

    Attributes:
        manager_class: Component manager class (must expose
            ``migrate(env_name, **kwargs) -> str``).
        config_dir: Configuration directory passed to the manager
            constructor.
    """

    def __init__(self, manager_class: type, config_dir: Path) -> None:
        """Initialize adapter for a manager class.

        Args:
            manager_class: Component manager class.
            config_dir: Configuration directory to pass through.
        """
        self.manager_class = manager_class
        self.config_dir = config_dir

    def extract(self, env_name: str, **kwargs: Any) -> str:
        """Instantiate the manager and call its ``migrate`` method.

        Args:
            env_name: Environment name.
            **kwargs: Per-component keyword arguments
                (e.g., ``interfaces`` for ISC-to-Kea).

        Returns:
            InfraFoundry YAML string.
        """
        manager = self.manager_class(self.config_dir)
        result: str = manager.migrate(env_name, **kwargs)
        return result

    def __repr__(self) -> str:
        """Return a debug-friendly representation."""
        return (
            f"_ExtractorAdapter(manager_class={self.manager_class.__name__}, "
            f"config_dir={self.config_dir!r})"
        )


class OPNsenseProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
):
    """OPNsense provider for managing firewall rules, VLANs, and routing."""

    _OPNSENSE_TFVARS_MAPPING: ClassVar[dict[str, str]] = {
        key: f"opnsense_{key}" for key in ("api_url", "api_key", "api_secret")
    }

    #: Types with a registered manager that ``get_resource_types`` still
    #: rejects as unverified. Empty since #1149 moved ``system.firmware`` and
    #: ``system.tuning`` to the 26.1 endpoints; kept as the mechanism for a
    #: future manager that has not been verified against a live box.
    UNVERIFIED_RESOURCE_TYPES: ClassVar[frozenset[str]] = frozenset()

    #: Types whose endpoints 404 on OPNsense 26.1 and have no API replacement;
    #: their implementation was removed in #1244. Mapped to the reason shown by
    #: ``infra plan``/``apply`` and ``infra doctor`` (#1149). The page names
    #: are the legacy GUI pages; the remotebackup page name is an inference.
    UNSUPPORTED_RESOURCE_TYPES: ClassVar[dict[str, str]] = {
        "system.hostname": (
            "not supported through the OPNsense API on 26.1; configured on the "
            "legacy System > Settings > General page"
        ),
        "system.dns": (
            "not supported through the OPNsense API on 26.1; configured on the "
            "legacy System > Settings > General page"
        ),
        "system.ssh": (
            "not supported through the OPNsense API on 26.1; configured on the "
            "legacy System > Settings > Administration page"
        ),
        "system.webgui": (
            "not supported through the OPNsense API on 26.1; configured on the "
            "legacy System > Settings > Administration page"
        ),
        "system.remotebackup": (
            "not supported through the OPNsense API on 26.1; configured on the "
            "legacy System > Configuration > Backups page (Google Drive)"
        ),
    }

    def __init__(self, config_dir: Path, output_dir: Path, firewall: str | None = None) -> None:
        """Initialize OPNsense provider.

        Args:
            config_dir: Configuration directory.
            output_dir: Output directory for generated files.
            firewall: Firewall name for a provider instance (#1450). The provider is
                then named ``opnsense@<firewall>``; the default is the plain primary.
        """
        super().__init__(
            "opnsense" if firewall is None else qualified_provider_id("opnsense", firewall),
            config_dir,
            output_dir,
        )
        self._firewall = firewall
        self._label_cache: dict[str, str | None] = {}
        # Use TemplateRendererMixin to set up Jinja2 environment
        self._setup_template_environment()
        # Add base64 encoding filter for Ansible templates
        self.jinja_env.filters["b64encode"] = lambda s: base64.b64encode(s.encode()).decode()
        # Register migrate extractors for the CLI ``config migrate`` command.
        # Must run after ``self.config_dir`` is set by ProviderBase.__init__.
        # Extractors are keyed by the plain provider name and bound to ``config_dir``,
        # which every instance shares, so only the base provider registers them.
        if firewall is None:
            self._register_extractors()

    def spawn_instance(self, name: str) -> Self:
        """Return a provider for the named firewall instance (#1450).

        Args:
            name: Firewall name from ``provider_settings.opnsense.firewalls``.

        Returns:
            A new provider named ``opnsense@<name>`` sharing this provider's directories.
        """
        instance = type(self)(self.config_dir, self.base_output_dir, firewall=name)
        current = getattr(self, "_current_environment", None)
        if current:
            instance.set_environment(current)
        return instance

    def firewall_label(self, env_name: str) -> str | None:
        """Return the firewall name for output labels, or ``None`` for a flat config (#1450).

        Duck-typed hook read by ``OPNsenseDirectRunner`` and the validators. The result
        is cached per environment.

        Args:
            env_name: Environment whose settings declare the firewalls.

        Returns:
            The firewall name when ``firewalls:`` is declared (the primary included).
        """
        if env_name not in self._label_cache:
            from infrafoundry.core.config import ConfigManager

            try:
                env_config = ConfigManager(self.config_dir).load_environment(env_name)
            except FileNotFoundError, OSError:
                label = None
            else:
                label = firewall_label(env_config, self.name)
            self._label_cache[env_name] = label
        return self._label_cache[env_name]

    def _ha_scope(self, env_config: EnvironmentConfig) -> HaSyncScope | None:
        """Return the config-sync scope of this firewall, loading the resources it needs."""
        if ha_primary_name(env_config, self.name) is None:
            return None
        from infrafoundry.core.config import ConfigManager

        resources = ConfigManager(self.config_dir).get_all_resources_all_providers(env_config.name)
        return ha_sync_scope(env_config, resources, self.name)

    def _ha_primary_carp_vips(
        self, env_config: EnvironmentConfig, resources: list[ResourceConfig]
    ) -> _CarpVipKwargs:
        """Return the validator argument naming the primary's synced CARP virtual IPs.

        Empty, without loading anything, unless an instance in scope sets
        ``carp_depend_on`` and this firewall is an HA backup; also empty when the
        primary does not sync its virtual IPs.
        """
        if not any(
            r.type == "openvpn.instances"
            and isinstance(r.config, dict)
            and r.config.get("carp_depend_on") is not None
            for r in resources
        ):
            return {}
        if ha_primary_name(env_config, self.name) is None:
            return {}
        from infrafoundry.core.config import ConfigManager

        everything = ConfigManager(self.config_dir).get_all_resources_all_providers(env_config.name)
        scope = ha_sync_scope(env_config, everything, self.name)
        vip_type = "interfaces.virtual_ips"
        if scope is None or (vip_type not in scope["synced"] and vip_type not in scope["unknown"]):
            return {}
        ids = ha_primary_provider_ids(env_config, scope["primary"])
        primary = [r for r in everything if r.provider in ids]
        vips = declared_carp_vips(
            [r for r in primary if r.type == vip_type], build_xref_index(primary)
        )
        return {"ha_primary_carp_vips": vips} if vips else {}

    def ha_sync_scope(self, env_name: str) -> HaSyncScope | None:
        """Return the types an HA primary's config sync owns on this firewall (#2152).

        Duck-typed hook read by ``OPNsenseDirectRunner``. It reads the primary's
        ``hasync.settings`` from YAML, so a plan of the backup needs no other box.

        Args:
            env_name: Environment whose settings declare the firewalls.

        Returns:
            ``None`` when this firewall is nobody's ``ha_backup`` (or the environment
            has no settings file). A configuration that fails to load raises.
        """
        from infrafoundry.core.config import ConfigManager

        manager = ConfigManager(self.config_dir)
        try:
            env_config = manager.load_environment(env_name)
        except FileNotFoundError:
            if (manager.base_dir / env_name / "settings.yaml").exists():
                raise  # the environment exists but does not load: its ha_backup is unknown
            return None  # no environment on disk, so no firewalls declare an ha_backup
        if not env_config:
            return None
        return self._ha_scope(env_config)

    def _register_extractors(self) -> None:
        """Register per-component extractors with the global registry.

        Each extractor is an :class:`_ExtractorAdapter` that binds a
        component manager class to ``self.config_dir`` and exposes the
        :class:`infrafoundry.core.extractors.Extractor` Protocol surface
        (``extract(env_name, **kwargs) -> str``). The CLI ``config migrate``
        command looks up extractors by ``(provider_name, resource_type)``
        and calls ``.extract(...)`` directly — no per-component if/elif
        chain on the CLI side, no per-component method on the provider.

        Re-registration silently overwrites prior entries (matches
        ``RunnerRegistry`` semantics), so re-instantiating the provider
        in tests doesn't error.
        """
        from infrafoundry.core.extractors import register_extractor

        from .components.acmeclient import (
            AcmeClientAccountsManager,
            AcmeClientActionsManager,
            AcmeClientCertsManager,
            AcmeClientValidationsManager,
        )
        from .components.acmeclient_settings import AcmeClientSettingsManager
        from .components.alias import AliasManager
        from .components.cron_jobs import CronJobsManager
        from .components.firewall_categories import FirewallCategoryManager  # #1286
        from .components.firewall_rule import FirewallRuleManager
        from .components.gateway import GatewayManager
        from .components.hasync_settings import HasyncSettingsManager  # #1389
        from .components.hostdiscovery import HostDiscoveryManager
        from .components.interface_assignment import InterfaceAssignmentManager
        from .components.interfaces_settings import InterfacesSettingsManager
        from .components.isc_to_kea_migration import ISCToKeaMigrationManager
        from .components.kea_dhcp import KeaDHCPManager
        from .components.kea_dhcp4_ha import KeaDHCPv4HAManager  # #1392
        from .components.kea_dhcp4_ha_peers import KeaDHCPv4HAPeerManager  # #1392
        from .components.kea_dhcp6_ha import KeaDHCPv6HAManager  # #2176
        from .components.kea_dhcp6_ha_peers import KeaDHCPv6HAPeerManager  # #2176
        from .components.monit import (
            MonitAlertsManager,
            MonitServicesManager,
            MonitTestsManager,
        )
        from .components.monit_settings import MonitSettingsManager
        from .components.nat_rule import NATRuleManager
        from .components.radvd import RadvdManager
        from .components.source_nat import SourceNatManager  # #1333
        from .components.static_route import StaticRouteManager
        from .components.syslog_settings import SyslogSettingsManager  # #804
        from .components.system_firmware import SystemFirmwareManager
        from .components.system_tuning import SystemTuningManager
        from .components.tailscale_auth import TailscaleAuthManager  # #787
        from .components.tailscale_settings import TailscaleSettingsManager  # #787
        from .components.tailscale_subnets import TailscaleSubnetManager  # #787
        from .components.unbound_forward import UnboundForwardManager
        from .components.unbound_host_alias import UnboundHostAliasManager
        from .components.unbound_host_override import UnboundHostOverrideManager
        from .components.unbound_settings import UnboundSettingsManager
        from .components.virtual_ip import VirtualIPManager
        from .components.vlan import VlanManager

        components: list[tuple[str, type]] = [
            ("interfaces.vlans", VlanManager),
            ("interfaces.assignments", InterfaceAssignmentManager),
            ("interfaces.settings", InterfacesSettingsManager),
            ("syslog.settings", SyslogSettingsManager),  # #804
            ("hasync.settings", HasyncSettingsManager),  # #1389
            ("firewall.aliases", AliasManager),
            ("firewall.source_nat", SourceNatManager),  # #1333
            ("firewall.nat", NATRuleManager),
            ("firewall.rules", FirewallRuleManager),
            ("firewall.categories", FirewallCategoryManager),  # #1286
            ("routing.gateways", GatewayManager),
            ("routing.static", StaticRouteManager),
            ("interfaces.virtual_ips", VirtualIPManager),
            ("unbound.host_overrides", UnboundHostOverrideManager),
            ("unbound.host_aliases", UnboundHostAliasManager),
            ("unbound.forwards", UnboundForwardManager),
            ("unbound.settings", UnboundSettingsManager),
            ("kea_dhcp", KeaDHCPManager),
            # #1392
            ("kea.dhcp4.ha", KeaDHCPv4HAManager),
            ("kea.dhcp4.ha_peers", KeaDHCPv4HAPeerManager),
            ("kea.dhcp6.ha", KeaDHCPv6HAManager),
            ("kea.dhcp6.ha_peers", KeaDHCPv6HAPeerManager),
            ("isc_to_kea", ISCToKeaMigrationManager),
            ("cron.jobs", CronJobsManager),
            ("hostdiscovery", HostDiscoveryManager),
            # #790
            ("acmeclient.settings", AcmeClientSettingsManager),
            ("acmeclient.accounts", AcmeClientAccountsManager),
            ("acmeclient.validations", AcmeClientValidationsManager),
            ("acmeclient.actions", AcmeClientActionsManager),
            ("acmeclient.certs", AcmeClientCertsManager),
            # #787
            ("tailscale.settings", TailscaleSettingsManager),
            ("tailscale.auth", TailscaleAuthManager),
            ("tailscale.subnets", TailscaleSubnetManager),
            # #791
            ("monit.settings", MonitSettingsManager),
            ("monit.alerts", MonitAlertsManager),
            ("monit.tests", MonitTestsManager),
            ("monit.services", MonitServicesManager),
            ("radvd", RadvdManager),
            ("system.firmware", SystemFirmwareManager),
            ("system.tuning", SystemTuningManager),
        ]
        for resource_type, manager_class in components:
            register_extractor(
                "opnsense",
                resource_type,
                _ExtractorAdapter(manager_class, self.config_dir),
            )

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate OPNsense configuration."""
        required_fields = ["name"]
        return all(field in config for field in required_fields)

    @override
    def get_terraform_env_vars(self) -> dict[str, str]:
        """Return TF_VAR_* env vars for OPNsense provider."""
        return self.build_terraform_env_vars(
            provider_name=self.name,
            mapping=self._OPNSENSE_TFVARS_MAPPING,
        )

    @override
    def _terraform_provider_settings(
        self, env_config: EnvironmentConfig, provider_name: str
    ) -> dict[str, Any] | None:
        """Return this firewall's own settings, not the raw ``opnsense`` mapping."""
        return firewall_settings(env_config, provider_name)

    @override
    def _allows_settings_env_override(self, provider_name: str) -> bool:
        """Allow gated env overrides for the primary firewall only (ADR-0024)."""
        return allows_env_override(provider_name)

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Generate Terraform configuration for OPNsense resources.

        After #782, every OPNsense resource type is managed via
        ``OPNsenseDirectRunner`` (per ADR-0014, ADR-0015) — no
        terraform write paths remain. This method now only emits the
        backend/provider/variables scaffold and the outputs block, both
        of which are still terraform-side concerns (state backend
        configuration, environment-variable mapping, output
        declarations) but produce no resource blocks.
        """
        resources_by_type = self.prepare_terraform_generation(resources)

        # Generate backend configuration if remote backend is configured
        self.render_backend()

        # Generate provider configuration
        self.render_provider_and_variables()

        # Generate outputs
        self.render_outputs_terraform(resources_by_type)

    def generate_opnsense_direct(self, resources: list[ResourceConfig]) -> None:
        """No-op generator hook for the direct-API runner (ADR-0014).

        ``orchestrator_workflows.py`` requires ``generate_<tool_name>`` to
        exist on the provider in order to dispatch a runner; the direct-API
        runner reads YAML at runtime via the component manager, so this
        method just satisfies the dispatch contract.

        Args:
            resources: All provider resources for the env (passed through
                the orchestrator's regenerate-IaC-configs hook). Unused
                here — the runner re-reads them via ConfigManager.
        """
        del resources  # consumed by the runner directly via ConfigManager
        logger.debug("generate_opnsense_direct invoked; runner will read resources at apply time")

    def get_direct_api_resource_types(self) -> dict[str, type[Any]]:
        """Map InfraFoundry resource type names to their direct-API component manager.

        The ``OPNsenseDirectRunner`` iterates this dict to dispatch
        plan/apply/destroy/get_resource_ids across every component that
        opted into the direct-API path (ADR-0014). Adding a new entry
        here is the only provider-side change required to wire a new
        component into the runner.

        Returns:
            ``{resource_type_name: component_manager_class}`` mapping. The
            value type is annotated as ``type[Any]`` to avoid a hard import
            of ``BaseComponentManager`` at module-load time; the runner
            knows the duck-typed surface (``plan``, ``apply``, ``destroy``,
            ``get_resource_ids``) each manager must expose.
        """
        from .components.acmeclient import (
            AcmeClientAccountsManager,
            AcmeClientActionsManager,
            AcmeClientCertsManager,
            AcmeClientValidationsManager,
        )
        from .components.acmeclient_settings import AcmeClientSettingsManager
        from .components.alias import AliasManager
        from .components.cron_jobs import CronJobsManager
        from .components.firewall_categories import FirewallCategoryManager  # #1286
        from .components.firewall_rule import FirewallRuleManager
        from .components.gateway import GatewayManager
        from .components.hasync_settings import HasyncSettingsManager  # #1389
        from .components.hostdiscovery import HostDiscoveryManager
        from .components.interface_assignment import InterfaceAssignmentManager
        from .components.interfaces_settings import InterfacesSettingsManager
        from .components.kea_dhcp4_ha import KeaDHCPv4HAManager  # #1392
        from .components.kea_dhcp4_ha_peers import KeaDHCPv4HAPeerManager  # #1392
        from .components.kea_dhcp4_reservation import KeaDHCPv4ReservationManager
        from .components.kea_dhcp4_subnet import KeaDHCPv4SubnetManager
        from .components.kea_dhcp6_ha import KeaDHCPv6HAManager  # #2176
        from .components.kea_dhcp6_ha_peers import KeaDHCPv6HAPeerManager  # #2176
        from .components.kea_dhcp6_reservation import KeaDHCPv6ReservationManager
        from .components.kea_dhcp6_subnet import KeaDHCPv6SubnetManager
        from .components.monit import (
            MonitAlertsManager,
            MonitServicesManager,
            MonitTestsManager,
        )
        from .components.monit_settings import MonitSettingsManager
        from .components.nat_rule import NATRuleManager
        from .components.openvpn_instances import OpenVpnInstanceManager
        from .components.openvpn_static_keys import OpenVpnStaticKeyManager
        from .components.radvd import RadvdManager
        from .components.source_nat import SourceNatManager  # #1333
        from .components.static_route import StaticRouteManager
        from .components.syslog_settings import SyslogSettingsManager  # #804
        from .components.system_firmware import SystemFirmwareManager
        from .components.system_groups import GroupManager
        from .components.system_tuning import SystemTuningManager
        from .components.system_users import UserManager
        from .components.system_watchdog import SystemWatchdogManager
        from .components.tailscale_auth import TailscaleAuthManager  # #787
        from .components.tailscale_settings import TailscaleSettingsManager  # #787
        from .components.tailscale_subnets import TailscaleSubnetManager  # #787
        from .components.trust_ca import TrustCaManager
        from .components.trust_cert import TrustCertManager
        from .components.unbound_advanced import UnboundAdvancedManager
        from .components.unbound_forward import UnboundForwardManager
        from .components.unbound_host_alias import UnboundHostAliasManager
        from .components.unbound_host_override import UnboundHostOverrideManager
        from .components.unbound_settings import UnboundSettingsManager
        from .components.virtual_ip import VirtualIPManager
        from .components.vlan import VlanManager

        # Iteration order matches Python dict insertion order (preserved by
        # ``OPNsenseDirectRunner``). ``system.*`` singletons run first so
        # that ``system.firmware`` (#806's keystone) installs contrib
        # plugins before any subsequent component depends on the
        # plugin-installed controllers (e.g., ``os-acme-client`` for #790, whose types run last; the
        # modern OpenVPN instances of #808 are stock and need no plugin).
        # DHCPv4/DHCPv6 subnets must be
        # applied before reservations because reservations resolve their
        # subnet UUID via ``search_dhcpv4_subnets`` / ``search_dhcpv6_subnets``
        # at apply time — a brand-new subnet must exist on the box before its
        # reservations can reference it. Gateways and static routes are applied
        # before ``firewall.rules`` so a rule's ``gateway:`` names a gateway that
        # already exists (#1269). Deletes run the other way: every type that depends
        # on another table type declares ``SPLIT_DELETE_PHASE`` (the kea managers,
        # firewall rules, NAT, gateways, static routes, virtual IPs, interface
        # assignments and radvd), so the runner deletes those types in reverse table
        # order first and only adds and updates in this order, which removes a child
        # before its parent (#1264, #1269). Assignments split so one is deleted before
        # the VLAN it uses (#1271), and radvd so its entry is deleted before the
        # assignment (#1272). Exempt: ``unbound.host_aliases`` (OPNsense cascades the
        # delete). Aliases are
        # applied before ``nat_rules`` and ``firewall_rules`` so the alias names those
        # rules reference exist on the box first (#775).
        # ``unbound_host_override`` is applied before ``unbound_host_alias``
        # so a brand-new override exists on the box before any aliases
        # reference it (#776).
        # ``firewall.categories`` (#1286) follows rules, NAT and aliases, so its deletes
        # run after theirs without a split phase; a category still in use is kept.
        return {
            "system.firmware": SystemFirmwareManager,
            "system.tuning": SystemTuningManager,
            # #805: users before groups; groups resolve member_refs to live uids.
            "system.users": UserManager,
            "system.groups": GroupManager,
            "interfaces.settings": InterfacesSettingsManager,
            "syslog.settings": SyslogSettingsManager,  # #804
            "interfaces.vlans": VlanManager,
            "interfaces.assignments": InterfaceAssignmentManager,
            "firewall.aliases": AliasManager,
            # #1333: the outbound NAT mode before the rules it governs
            "firewall.source_nat": SourceNatManager,
            "firewall.nat": NATRuleManager,
            "routing.gateways": GatewayManager,
            "routing.static": StaticRouteManager,
            "firewall.rules": FirewallRuleManager,
            # #1286: references to a category are uuids, so only delete order matters.
            # Placed after rules, NAT and aliases, it deletes after them without a split.
            "firewall.categories": FirewallCategoryManager,
            "interfaces.virtual_ips": VirtualIPManager,
            # #1389: after the assignments and the CARP VIPs it pairs with
            "hasync.settings": HasyncSettingsManager,
            "unbound.host_overrides": UnboundHostOverrideManager,
            "unbound.host_aliases": UnboundHostAliasManager,
            "unbound.forwards": UnboundForwardManager,
            "unbound.advanced": UnboundAdvancedManager,
            "unbound.settings": UnboundSettingsManager,
            # #1392: HA before the subnets. Writing ``kea/dhcpv4/set`` makes OPNsense
            # re-run option-data auto-collect on every ``auto_collect`` subnet, overwriting
            # explicit option data; the subnet write that follows restores it in the same
            # apply. Peers go before the settings, so on enable the peers exist before
            # ``enabled`` / ``this_server_name`` are written. Nothing references a peer by
            # uuid, so no split delete phase. The order is not encoded in
            # ``get_dependencies``: a subnet dependency on ``kea.dhcp4.ha`` would force
            # subnets and reservations to split their deletes.
            "kea.dhcp4.ha_peers": KeaDHCPv4HAPeerManager,
            "kea.dhcp4.ha": KeaDHCPv4HAManager,
            "kea.dhcp4.subnets": KeaDHCPv4SubnetManager,
            "kea.dhcp4.reservations": KeaDHCPv4ReservationManager,
            # #2176: DHCPv6 HA before its subnets, in the same order as DHCPv4.
            "kea.dhcp6.ha_peers": KeaDHCPv6HAPeerManager,
            "kea.dhcp6.ha": KeaDHCPv6HAManager,
            "kea.dhcp6.subnets": KeaDHCPv6SubnetManager,
            "kea.dhcp6.reservations": KeaDHCPv6ReservationManager,
            "radvd": RadvdManager,
            "cron.jobs": CronJobsManager,
            "trust.cas": TrustCaManager,
            "trust.certs": TrustCertManager,
            # #1319: static keys apply before the instances that reference them.
            "openvpn.static_keys": OpenVpnStaticKeyManager,
            # #808, #1320, #1319: client instances resolve ``ca_ref`` against trust.cas,
            # ``cert_ref`` against trust.certs and ``tls_key_ref`` against static keys.
            "openvpn.instances": OpenVpnInstanceManager,
            # #792: depends on interfaces.assignments for its interface list.
            "hostdiscovery": HostDiscoveryManager,
            # #790 (os-acme-client, installed by ``system.firmware``): settings first,
            # then the three types a certificate references, then the certificates.
            # Certificates resolve ``account``, ``validation`` and ``restart_actions``
            # by handle, and delete before the types they use.
            "acmeclient.settings": AcmeClientSettingsManager,
            "acmeclient.accounts": AcmeClientAccountsManager,
            "acmeclient.validations": AcmeClientValidationsManager,
            "acmeclient.actions": AcmeClientActionsManager,
            "acmeclient.certs": AcmeClientCertsManager,
            # #787 (os-tailscale, installed by ``system.firmware``): settings, then auth,
            # then the subnet list.
            "tailscale.settings": TailscaleSettingsManager,
            "tailscale.auth": TailscaleAuthManager,
            "tailscale.subnets": TailscaleSubnetManager,
            # #791 (monit, core OPNsense): settings, alerts, then the tests a service
            # references, then the services (which delete before the tests).
            "monit.settings": MonitSettingsManager,
            "monit.alerts": MonitAlertsManager,
            "monit.tests": MonitTestsManager,
            "monit.services": MonitServicesManager,
            # #2123: last, so the timer is armed after every other change of the run.
            "system.watchdog": SystemWatchdogManager,
        }

    def get_finalization_hooks(self) -> dict[str, Callable[[str], None]]:
        """Return end-of-apply hooks the direct-API runner fires per key (#758, #776, #777).

        Not part of this table: :meth:`post_apply_hook` (#1390) syncs the config to the
        HA backup once per apply, whatever changed.

        Each component manager opts in by declaring a ``FINALIZATION_HOOK``
        ClassVar; ``OPNsenseDirectRunner`` collects those keys for managers
        that mutated state during a given apply, dedupes them, and calls
        the matching callable here exactly once.

        Registered hooks:

        - ``kea_reconfigure`` — shared by :class:`KeaDHCPv4SubnetManager`,
          :class:`KeaDHCPv4ReservationManager`, :class:`KeaDHCPv6SubnetManager`,
          :class:`KeaDHCPv6ReservationManager` and the DHCPv4 HA managers
          :class:`KeaDHCPv4HAManager` and :class:`KeaDHCPv4HAPeerManager` (#1392) so a single
          ``kea/service/reconfigure`` call fires per apply when any Kea
          component changed state. Renamed from the original
          ``kea_dhcp6_reconfigure`` (#758) to drop the v6-specific suffix
          when DHCPv4 was migrated to direct-API (#777, #778).
        - ``unbound_reconfigure`` (#776) — shared by
          :class:`UnboundHostOverrideManager`, :class:`UnboundHostAliasManager`,
          :class:`UnboundForwardManager`, :class:`UnboundAdvancedManager` (#1254)
          and :class:`UnboundSettingsManager` (#1091) so a single
          ``unbound/service/reconfigure`` call fires per apply when any of the
          five unbound components changed state.
        - ``interfaces_settings_reconfigure`` (#1092) — fired by
          :class:`InterfacesSettingsManager` when the interface settings changed.

        - ``syslog_reconfigure`` (#804) — fired by :class:`SyslogSettingsManager`.
        - ``hasync_reconfigure`` (#1389) — fired by :class:`HasyncSettingsManager`.
        - ``source_nat_apply`` (#1333) — fired by :class:`SourceNatManager`.
        - ``hostdiscovery_reconfigure`` (#792) — fired by :class:`HostDiscoveryManager`
          when the host-discovery settings changed.

        - ``openvpn_reconfigure`` (#808) — fired by :class:`OpenVpnInstanceManager`
          so a single ``openvpn/service/reconfigure`` call fires per apply. The
          :class:`OpenVpnStaticKeyManager` (#1319) shares the key; the runner dedupes it.

        - ``acmeclient_reconfigure`` (#790) — shared by the five ``acmeclient.*``
          managers so a single ``acmeclient/service/reconfigure`` call fires per apply.

        - ``tailscale_reconfigure`` (#787) — shared by the three ``tailscale.*``
          managers so a single ``tailscale/service/reconfigure`` call fires per apply.

        - ``monit_reconfigure`` (#791) — shared by the four ``monit.*``
          managers so a single ``monit/service/reconfigure`` call fires per apply.

        ``kea_reconfigure`` stays one call per apply, after every Kea write (#2000); Kea
        keeps serving its old configuration until then.

        The mechanism is generic — future components with shared post-apply
        work register their own key here.

        Returns:
            ``{hook_key: callable(env_name)}`` mapping; missing keys are a
            graceful no-op on the runner side.
        """
        return {
            "kea_reconfigure": self._reconfigure_kea,
            "unbound_reconfigure": self._reconfigure_unbound,
            "radvd_reconfigure": self._reconfigure_radvd,
            "cron_reconfigure": self._reconfigure_cron,
            "openvpn_reconfigure": self._reconfigure_openvpn,
            "tunables_reconfigure": self._reconfigure_tunables,
            "interfaces_settings_reconfigure": self._reconfigure_interfaces_settings,
            "syslog_reconfigure": self._reconfigure_syslog,  # #804
            "hasync_reconfigure": self._reconfigure_hasync,  # #1389
            "source_nat_apply": self._apply_source_nat,  # #1333
            "hostdiscovery_reconfigure": self._reconfigure_hostdiscovery,
            "acmeclient_reconfigure": self._reconfigure_acmeclient,  # #790
            "tailscale_reconfigure": self._reconfigure_tailscale,  # #787
            "monit_reconfigure": self._reconfigure_monit,  # #791
        }

    def check_endpoint_support(
        self, env_name: str, resource_types: Iterable[str]
    ) -> dict[str, list[str]]:
        """Check the resource types' endpoints against the box's OPNsense version (#1239).

        Duck-typed hook read by ``OPNsenseDirectRunner.plan``: the runner never
        imports this provider.

        Args:
            env_name: Environment whose OPNsense settings identify the box.
            resource_types: Resource types about to be planned.

        Returns:
            ``{"errors": [...], "warnings": [...]}``. Unreadable settings or an
            unknown box version yield a warning, never an error.
        """
        from .endpoint_support import check_box
        from .services.base import BaseService

        types = list(resource_types)
        try:
            client = BaseService.client_from_environment(env_name, self.name, self.config_dir)
        except ValueError as exc:
            return {
                "errors": [],
                "warnings": [f"opnsense endpoint check skipped: {exc}"],
            }
        result = check_box(client, types)
        return {"errors": result.errors, "warnings": result.warnings}

    def _reconfigure_kea(self, env_name: str) -> None:
        """Reconfigure the Kea DHCP service after a DHCPv4 or DHCPv6 mutation.

        Used by :meth:`get_finalization_hooks` so the OPNsense direct-API
        runner can fire a single Kea reconfigure after any of the four
        Kea managers (DHCPv4 + DHCPv6, subnet + reservation) have
        applied. The OPNsense ``kea/service/reconfigure`` endpoint is
        shared between v4 and v6, so one call covers both. Hook errors
        propagate, failing the apply.

        Args:
            env_name: Active environment name (matches the runner's hook
                contract — ``hook(env_name) -> None``).
        """
        from .services.kea_dhcp import KeaDHCPService

        service = KeaDHCPService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    @override
    def dhcp_lease_mismatches(self, env_name: str, macs: Collection[str] = ()) -> dict[str, str]:
        """Return the DHCPv4 clients that do not hold their reserved address (#2000).

        Args:
            env_name: Active environment name.
            macs: Clients that must already hold their reservation, even with no lease yet.

        Returns:
            MAC to message; see :func:`.components._kea_leases.lease_mismatches`.
        """
        from .components._kea_leases import active_leases, lease_mismatches
        from .services.kea_dhcp import KeaDHCPService

        service = KeaDHCPService.from_environment(env_name, self.name, self.config_dir)
        leases = active_leases(service.search_dhcpv4_leases(), time.time())
        return lease_mismatches(leases, service.search_dhcpv4_reservations(), list(macs))

    def _reconfigure_unbound(self, env_name: str) -> None:
        """Reconfigure the Unbound service after any unbound mutation (#776).

        Used by :meth:`get_finalization_hooks` so the OPNsense direct-API
        runner can fire a single ``unbound/service/reconfigure`` call after
        the host_override, host_alias, forward, and advanced managers have
        applied. All unbound services share the same reconfigure verb, so any
        of the three service instances works; this implementation uses
        :class:`UnboundHostOverrideService` arbitrarily. Hook errors
        propagate, failing the apply.

        Args:
            env_name: Active environment name (matches the runner's hook
                contract — ``hook(env_name) -> None``).
        """
        from .services.unbound_host_override import UnboundHostOverrideService

        service = UnboundHostOverrideService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_radvd(self, env_name: str) -> None:
        """Reconfigure the radvd daemon after any radvd record mutation (#788).

        Used by :meth:`get_finalization_hooks` so the OPNsense direct-API
        runner can fire a single ``radvd/service/reconfigure`` call after
        the per-interface adds/updates/deletes from
        :class:`RadvdManager.apply` have completed. Hook errors propagate,
        failing the apply.

        Args:
            env_name: Active environment name (matches the runner's hook
                contract — ``hook(env_name) -> None``).
        """
        from .services.radvd import RadvdService

        service = RadvdService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_cron(self, env_name: str) -> None:
        """Reconfigure the cron daemon after any cron-job mutation (#789).

        Used by :meth:`get_finalization_hooks` so the OPNsense direct-API
        runner can fire a single ``cron/service/reconfigure`` call after
        :class:`CronJobsManager.apply` has completed. Hook errors propagate,
        failing the apply.

        Args:
            env_name: Active environment name (matches the runner's hook
                contract — ``hook(env_name) -> None``).
        """
        from .services.cron_jobs import CronJobsService

        service = CronJobsService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_openvpn(self, env_name: str) -> None:
        """Reconfigure OpenVPN after any client-instance or static-key mutation (#808, #1319).

        Used by :meth:`get_finalization_hooks` so the direct-API runner fires a
        single ``openvpn/service/reconfigure`` call after the instance adds,
        updates and deletes. Hook errors propagate, failing the apply.

        Args:
            env_name: Active environment name (matches the runner's hook
                contract — ``hook(env_name) -> None``).
        """
        from .services.openvpn_instances import OpenVpnInstanceService

        service = OpenVpnInstanceService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_tunables(self, env_name: str) -> None:
        """Reconfigure system tunables after any tunable mutation (#1149).

        Used by :meth:`get_finalization_hooks` so one
        ``core/tunables/reconfigure`` call fires per apply. Hook errors
        propagate, failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.system_tuning import SystemTuningService

        service = SystemTuningService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_interfaces_settings(self, env_name: str) -> None:
        """Reconfigure interface settings after a settings change (#1092).

        Used by :meth:`get_finalization_hooks` so one
        ``interfaces/settings/reconfigure`` call fires per apply, only when the
        settings changed. Reconfigure re-applies hardware flags to every
        interface, which on some NICs can briefly reset the link. Unverified
        against a live box. Hook errors propagate, failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.interfaces_settings import InterfacesSettingsService

        service = InterfacesSettingsService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_syslog(self, env_name: str) -> None:
        """Reconfigure the syslog daemon after a settings change (#804).

        Used by :meth:`get_finalization_hooks` so one ``syslog/service/reconfigure``
        call fires per apply, only when the settings changed. Unverified against a
        live box. Hook errors propagate, failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.syslog_settings import SyslogSettingsService

        service = SyslogSettingsService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def post_apply_hook(self, env_name: str, changed: bool) -> str:
        """Sync the config to the HA backup after a successful apply or destroy (#1390, #1442).

        Called once by ``OPNsenseDirectRunner.apply`` after the finalization hooks, and
        once by ``OPNsenseDirectRunner.destroy`` after every component destroyed, on the
        success path only. Errors propagate, failing the apply or destroy.

        Args:
            env_name: Active environment name.
            changed: True when the run created, updated or deleted anything.

        Returns:
            A status line for the runner to print.
        """
        from .services.hasync_status import run_ha_sync_after_apply

        return run_ha_sync_after_apply(env_name, self.name, self.config_dir, changed)

    def reconcile_dhcp_lease_subnets(self, env_name: str, fix: bool) -> dict[str, list[str]]:
        """List, and with ``fix`` correct, the DHCPv4 leases with a wrong subnet ID (#2105).

        Called by ``OPNsenseDirectRunner`` (duck-typed, not part of ``ProviderBase``): at the
        end of a plan with ``fix=False`` and after the finalization hooks of an apply with
        ``fix=True``. Never raises.

        Args:
            env_name: Active environment name.
            fix: Send the correcting Kea commands instead of only listing them.

        Returns:
            ``{"report": [...], "warnings": [...]}``.
        """
        from .services.kea_lease_subnets import reconcile

        return reconcile(env_name, self.name, self.config_dir, fix=fix)

    def _reconfigure_hasync(self, env_name: str) -> None:
        """Reload the HA sync settings after a change (#1389).

        Used by :meth:`get_finalization_hooks` so one ``core/hasync/reconfigure``
        call fires per apply, only when the settings changed. Hook errors propagate,
        failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.hasync_settings import HasyncSettingsService

        service = HasyncSettingsService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _apply_source_nat(self, env_name: str) -> None:
        """Apply the outbound NAT mode after a change (#1333).

        Used by :meth:`get_finalization_hooks` so one ``firewall/source_nat/apply``
        call fires per apply, only when the mode changed. Hook errors propagate,
        failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.source_nat import SourceNatService

        service = SourceNatService.from_environment(env_name, self.name, self.config_dir)
        service.apply()

    def _reconfigure_acmeclient(self, env_name: str) -> None:
        """Reconfigure the ACME client after any settings or list change (#790).

        Used by :meth:`get_finalization_hooks` so one ``acmeclient/service/reconfigure``
        call fires per apply, shared by the five ``acmeclient.*`` managers. Unverified
        against a live box. Hook errors propagate, failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.acmeclient_settings import AcmeClientSettingsService

        service = AcmeClientSettingsService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_tailscale(self, env_name: str) -> None:
        """Reconfigure Tailscale after any settings, auth or subnet change (#787).

        Used by :meth:`get_finalization_hooks` so one ``tailscale/service/reconfigure``
        call fires per apply, shared by the three ``tailscale.*`` managers. The endpoint
        was verified on a test firewall. Hook errors propagate,
        failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.tailscale_settings import TailscaleSettingsService

        service = TailscaleSettingsService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_monit(self, env_name: str) -> None:
        """Reconfigure monit after any settings, alert, test or service change (#791).

        Used by :meth:`get_finalization_hooks` so one ``monit/service/reconfigure`` call
        fires per apply, shared by the four ``monit.*`` managers. Hook errors propagate,
        failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.monit_settings import MonitSettingsService

        service = MonitSettingsService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    def _reconfigure_hostdiscovery(self, env_name: str) -> None:
        """Reconfigure host discovery after a settings change (#792).

        Used by :meth:`get_finalization_hooks` so one
        ``hostdiscovery/service/reconfigure`` call fires per apply, only when the
        settings changed. Verified against a live box. Hook errors propagate,
        failing the apply.

        Args:
            env_name: Active environment name.
        """
        from .services.hostdiscovery import HostDiscoveryService

        service = HostDiscoveryService.from_environment(env_name, self.name, self.config_dir)
        service.reconfigure()

    # All OPNsense components are now managed by ``OPNsenseDirectRunner``
    # (ADR-0014). Per-component history:
    # - ``firewall_rules`` (#724, ADR-0015), ``aliases`` (#775, firewall_alias),
    #   ``unbound_host_override`` / ``unbound_host_alias`` / ``unbound_forward``
    #   (#776), ``kea_dhcp6_subnet`` / ``kea_dhcp6_reservation`` (#758),
    #   ``kea_subnet`` / ``kea_reservation`` DHCPv4 (#777, #778), and
    #   ``dhcp_static_maps`` (#782, deletion — superseded by
    #   ``kea_reservation`` direct-API; the legacy
    #   ``opnsense_dhcpv4_static_map`` terraform resource never existed
    #   in browningluke/opnsense).
    # The ``generate_terraform`` body retains only backend / provider /
    # outputs scaffolding so the orchestrator's terraform-runner
    # registration stays consistent with the other terraform-using
    # providers.

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Generate Ansible playbooks for OPNsense configuration."""
        self.ensure_directories()

        # Generate main playbook
        content = self.render_template("opnsense/playbook.yml.j2", {"resources": resources})
        self._write_ansible_file("playbook.yml", content)

        # Generate inventory
        content = self.render_template("opnsense/inventory.yml.j2", {})
        self._write_ansible_file("inventory.yml", content)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types.

        Derived from the direct-API manager table, less
        ``UNVERIFIED_RESOURCE_TYPES`` and ``UNSUPPORTED_RESOURCE_TYPES``, so
        a new manager is accepted by ``Orchestrator.validate_resources``
        without a second list to keep in step (#1144, #1149).
        """
        return [
            resource_type
            for resource_type in self.get_direct_api_resource_types()
            if resource_type not in self.UNVERIFIED_RESOURCE_TYPES
            and resource_type not in self.UNSUPPORTED_RESOURCE_TYPES
        ]

    @override
    def get_unsupported_resource_types(self) -> dict[str, str]:
        """Return the types rejected with a reason (a copy, #1149)."""
        return dict(self.UNSUPPORTED_RESOURCE_TYPES)

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map InfraFoundry resource types to terraform resource types.

        After #782, every OPNsense resource type is managed by
        ``OPNsenseDirectRunner`` per ADR-0014 / ADR-0015 — no terraform
        write paths remain. The mapping is empty; the method is kept
        on the provider so the ``ProviderBase`` contract is satisfied
        and any future terraform-managed component can be added without
        an interface change.
        """
        return {}

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies."""
        return {
            "firewall.rules": [
                "firewall.aliases",
                "interfaces.vlans",
                "interfaces.assignments",
                "routing.gateways",
            ],
            "interfaces.vlans": [],
            "interfaces.assignments": ["interfaces.vlans"],
            "firewall.aliases": [],
            "kea.dhcp4.subnets": ["interfaces.vlans"],
            "kea.dhcp4.reservations": ["kea.dhcp4.subnets"],
            "kea.dhcp4.ha_peers": [],
            "kea.dhcp4.ha": ["kea.dhcp4.ha_peers"],
            "kea.dhcp6.ha_peers": [],
            "kea.dhcp6.ha": ["kea.dhcp6.ha_peers"],
            "kea.dhcp6.subnets": ["interfaces.vlans"],
            "kea.dhcp6.reservations": ["kea.dhcp6.subnets"],
            "unbound.host_overrides": [],
            "firewall.source_nat": [],  # #1333
            "firewall.nat": [
                "firewall.aliases",
                "interfaces.assignments",
                "firewall.source_nat",
            ],
            "routing.gateways": ["interfaces.assignments"],
            "routing.static": ["routing.gateways"],
            "interfaces.virtual_ips": ["interfaces.assignments"],
            "unbound.host_aliases": ["unbound.host_overrides"],
            "unbound.forwards": [],
            "unbound.advanced": [],
            "unbound.settings": [],
            "radvd": ["interfaces.assignments"],
            "cron.jobs": [],
            "trust.cas": [],
            "trust.certs": ["trust.cas"],
            "openvpn.static_keys": [],  # #1319
            "firewall.categories": [],  # #1286: references are uuids, not names
            "openvpn.instances": ["trust.cas", "trust.certs", "openvpn.static_keys"],
            "system.firmware": [],
            "system.tuning": [],
            # #805
            "system.users": [],
            "system.groups": ["system.users"],
            "interfaces.settings": [],
            "syslog.settings": [],  # #804
            "hasync.settings": ["interfaces.assignments"],  # #1389
            "hostdiscovery": ["interfaces.assignments"],
            # #790
            "acmeclient.settings": [],
            "acmeclient.accounts": [],
            "acmeclient.validations": [],
            "acmeclient.actions": [],
            "acmeclient.certs": [
                "acmeclient.accounts",
                "acmeclient.validations",
                "acmeclient.actions",
            ],
            # #787
            "tailscale.settings": [],
            "tailscale.auth": [],
            "tailscale.subnets": [],
            # #791
            "monit.settings": [],
            "monit.alerts": [],
            "monit.tests": [],
            "monit.services": ["monit.tests"],
            "system.watchdog": [],  # #2123
        }

    def _run_labelled(
        self,
        env_config: EnvironmentConfig,
        report: ValidationReport,
        checks: Callable[[OPNsenseValidator], None],
        *,
        resolve: bool,
    ) -> None:
        """Run ``checks`` for this firewall, labelling its new results (#1450).

        With ``firewalls:`` declared, every result the checks add gets a
        ``[<firewall>] `` message prefix so a report with several firewalls says
        which one each line is about. A flat configuration is left untouched.

        Args:
            env_config: Environment configuration.
            report: Report the validator adds to.
            checks: Callable running the checks on the per-firewall validator.
            resolve: Resolve ``secret://`` settings first (live checks). Offline checks pass
                False so no vault is contacted.
        """
        validator_env = env_config
        if resolve:
            resolved = resolved_env_or_report(env_config, self.name, report)
            if resolved is None:
                return
            validator_env = resolved
        validator = OPNsenseValidator(validator_env, report, provider_name=self.name)
        start = len(report.results)
        checks(validator)
        label = firewall_label(env_config, self.name)
        if label is None:
            return
        for result in report.results[start:]:
            result.message = f"[{label}] {result.message}"

    def _check_ha_scope(
        self,
        env_config: EnvironmentConfig,
        report: ValidationReport,
        resources: list[ResourceConfig],
    ) -> None:
        """Reject config-synced types declared for an HA backup (#2152).

        Runs without credentials, so a missing key cannot skip it.
        """
        scope = self._ha_scope(env_config)
        if scope is None and not any(r.type == "hasync.settings" for r in resources):
            return  # neither a backup's resources nor a sync target to check
        self._run_labelled(
            env_config,
            report,
            lambda v: v.validate_ha_sync_scope(resources, scope),
            resolve=False,
        )

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Validate connectivity to OPNsense API."""
        self._run_labelled(env_config, report, lambda v: v.validate_connectivity(), resolve=True)

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate that referenced OPNsense resources exist."""

        self._check_ha_scope(env_config, report, resources)
        carp = self._ha_primary_carp_vips(env_config, resources)

        def checks(validator: OPNsenseValidator) -> None:
            validator.validate_references(resources, **carp)
            validator.validate_endpoint_support(resources)
            validator.validate_ha_health()  # #1393

        self._run_labelled(env_config, report, checks, resolve=True)

    def validate_references_in_context(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Validate *resources*, resolving names against *reference_resources* (#1133)."""

        self._check_ha_scope(env_config, report, resources)
        carp = self._ha_primary_carp_vips(env_config, resources)

        def checks(validator: OPNsenseValidator) -> None:
            validator.validate_references(resources, reference_resources, **carp)
            validator.validate_endpoint_support(resources)
            validator.validate_ha_health()  # #1393

        self._run_labelled(env_config, report, checks, resolve=True)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run the validation that needs no credentials or network (#1433).

        Endpoint support is not checked here: the direct runner's plan already does.
        """
        self._check_ha_scope(env_config, report, resources)
        carp = self._ha_primary_carp_vips(env_config, resources)
        self._run_labelled(
            env_config,
            report,
            lambda v: v.validate_offline(resources, reference_resources, **carp),
            resolve=False,
        )

    def reset_kea_dhcpv4(self, env_name: str) -> None:
        """Reset (delete) all Kea DHCPv4 configuration.

        This removes all Kea DHCPv4 subnets and reservations from OPNsense,
        allowing a fresh configuration to be applied.

        Args:
            env_name: Environment name to reset
        """
        from .components.kea_dhcp import KeaDHCPManager

        manager = KeaDHCPManager(self.config_dir)
        manager.reset_dhcpv4(env_name, self.name)

    def reset_kea_dhcpv6(self, env_name: str) -> None:
        """Reset (delete) all Kea DHCPv6 configuration.

        This removes all Kea DHCPv6 subnets and reservations from OPNsense,
        allowing a fresh configuration to be applied.

        Args:
            env_name: Environment name to reset
        """
        from .components.kea_dhcp import KeaDHCPManager

        manager = KeaDHCPManager(self.config_dir)
        manager.reset_dhcpv6(env_name, self.name)

    def migrate_kea_dhcp(self, env_name: str) -> str:
        """Migrate current Kea DHCP configuration to InfraFoundry YAML.

        Reads the current Kea DHCPv4 and DHCPv6 configuration from OPNsense
        and generates InfraFoundry-compatible YAML configuration.

        .. deprecated::
            Use the :class:`infrafoundry.core.extractors.ExtractorRegistry`
            via ``get_extractor("opnsense", "kea_dhcp").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_kea_dhcp is deprecated; "
            'use get_extractor("opnsense", "kea_dhcp").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "kea_dhcp").extract(env_name)

    def migrate_vlan(self, env_name: str) -> str:
        """Migrate current VLAN configuration to InfraFoundry YAML.

        .. deprecated::
            Use ``get_extractor("opnsense", "interfaces.vlans").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_vlan is deprecated; "
            'use get_extractor("opnsense", "interfaces.vlans").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "interfaces.vlans").extract(env_name)

    def migrate_interface_assignment(self, env_name: str) -> str:
        """Migrate current interface assignments to InfraFoundry YAML.

        .. deprecated::
            Use
            ``get_extractor("opnsense", "interfaces.assignments").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_interface_assignment is deprecated; "
            'use get_extractor("opnsense", "interfaces.assignments").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "interfaces.assignments").extract(env_name)

    def migrate_nat_rule(self, env_name: str) -> str:
        """Migrate current NAT rules (outbound + 1:1) to InfraFoundry YAML.

        .. deprecated::
            Use ``get_extractor("opnsense", "firewall.nat").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_nat_rule is deprecated; "
            'use get_extractor("opnsense", "firewall.nat").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "firewall.nat").extract(env_name)

    def migrate_firewall_rule(self, env_name: str) -> str:
        """Migrate current firewall rules (MVC) to InfraFoundry YAML.

        .. deprecated::
            Use ``get_extractor("opnsense", "firewall.rules").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_firewall_rule is deprecated; "
            'use get_extractor("opnsense", "firewall.rules").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "firewall.rules").extract(env_name)

    def migrate_gateway(self, env_name: str) -> str:
        """Migrate current gateways to InfraFoundry YAML.

        .. deprecated::
            Use ``get_extractor("opnsense", "routing.gateways").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_gateway is deprecated; "
            'use get_extractor("opnsense", "routing.gateways").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "routing.gateways").extract(env_name)

    def migrate_static_route(self, env_name: str) -> str:
        """Migrate current static routes to InfraFoundry YAML.

        .. deprecated::
            Use
            ``get_extractor("opnsense", "routing.static").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_static_route is deprecated; "
            'use get_extractor("opnsense", "routing.static").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "routing.static").extract(env_name)

    def migrate_virtual_ip(self, env_name: str) -> str:
        """Migrate current virtual IPs (CARP / ipalias / proxyarp) to InfraFoundry YAML.

        .. deprecated::
            Use
            ``get_extractor("opnsense", "interfaces.virtual_ips").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_virtual_ip is deprecated; "
            'use get_extractor("opnsense", "interfaces.virtual_ips").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "interfaces.virtual_ips").extract(env_name)

    def migrate_unbound_host_alias(self, env_name: str) -> str:
        """Migrate current Unbound host aliases to InfraFoundry YAML.

        .. deprecated::
            Use
            ``get_extractor("opnsense", "unbound.host_aliases").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_unbound_host_alias is deprecated; "
            'use get_extractor("opnsense", "unbound.host_aliases").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "unbound.host_aliases").extract(env_name)

    def migrate_unbound_forward(self, env_name: str) -> str:
        """Migrate current Unbound forwarders to InfraFoundry YAML.

        .. deprecated::
            Use
            ``get_extractor("opnsense", "unbound.forwards").extract(env_name)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name

        Returns:
            YAML configuration as a string
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_unbound_forward is deprecated; "
            'use get_extractor("opnsense", "unbound.forwards").extract(env_name).',
            DeprecationWarning,
            stacklevel=2,
        )
        return get_extractor("opnsense", "unbound.forwards").extract(env_name)

    def migrate_isc_to_kea(self, env_name: str, interfaces: list[str] | None = None) -> str:
        """Migrate ISC DHCP configuration to Kea DHCP format.

        .. deprecated::
            Use
            ``get_extractor("opnsense", "isc_to_kea").extract(env_name, interfaces=...)``.
            This shim will be removed after one minor version.

        Args:
            env_name: Environment name
            interfaces: List of interfaces to migrate (None = all)

        Returns:
            YAML configuration as a string with Kea DHCP resources
        """
        from infrafoundry.core.extractors import get_extractor

        warnings.warn(
            "OPNsenseProvider.migrate_isc_to_kea is deprecated; "
            'use get_extractor("opnsense", "isc_to_kea").extract'
            "(env_name, interfaces=...).",
            DeprecationWarning,
            stacklevel=2,
        )
        kwargs: dict[str, Any] = {}
        if interfaces is not None:
            kwargs["interfaces"] = interfaces
        return get_extractor("opnsense", "isc_to_kea").extract(env_name, **kwargs)


def register_cli(provider_group: Any) -> None:
    """Attach the OPNsense subcommands to the ``foundry provider opnsense`` group.

    Args:
        provider_group: The Click group created for this provider.
    """
    # Imported here so that importing the provider does not pull in the CLI code.
    from .cli import opnsense as opnsense_cli_group

    for name, command in opnsense_cli_group.commands.items():
        provider_group.add_command(command, name=name)


def register() -> Any:
    """Return provider metadata for plugin discovery (the ``infrafoundry.providers`` entry point).

    The orchestrator still registers :class:`OPNsenseProvider` itself in ``cli/main.py``;
    plugin discovery only feeds the ``foundry provider`` command group.

    Returns:
        A ``ProviderMetadata`` describing the OPNsense provider.
    """
    from infrafoundry.providers.plugin_type import ProviderMetadata

    return ProviderMetadata(
        name="opnsense",
        version="0.1.0",
        description="OPNsense firewall provider",
        provider_class=OPNsenseProvider,
        resource_types=sorted(
            set(endpoints.RESOURCE_TYPE_ENDPOINTS)
            - set(OPNsenseProvider.UNSUPPORTED_RESOURCE_TYPES)
        ),
        cli_registration=register_cli,
    )
