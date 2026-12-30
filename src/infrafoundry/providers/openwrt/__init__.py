"""OpenWrt provider: manages one or several devices through generated playbooks.

The playbooks use the ``community.openwrt`` collection.

The provider writes an inventory, an ``ansible.cfg`` and ``openwrt.yml``. The playbook
stages UCI changes without committing; ``OpenWrtAnsibleRunner`` runs it in check mode
for ``plan`` and for the pre-apply check, and for real on ``apply`` and ``destroy``.
The real run commits through ``ubus call uci apply`` with rollback and confirms after
reconnecting (ADR-0028). Each device is a provider instance (ADR-0035).
Terraform has nothing to do here.

A ``glinet.firmware`` resource keeps a GL.iNet router's firmware at the vendor's latest
release (ADR-0036). ``plan`` reports whether an update is offered; ``apply`` never
installs one. ``foundry provider openwrt upgrade`` does.

A ``certificate`` target of ``provider: openwrt`` installs a Let's Encrypt certificate on a
GL.iNet router's nginx over SSH (#1687); ``plan`` warns when the router serves another one.

A ``glinet.host_allowlist`` resource declares the whole ``oui-httpd.main.allowed_host`` list
(the host names the admin page answers to) of a GL.iNet device (#1724).

A ``glinet.tailscale`` resource pins the Tailscale version of a GL.iNet router (#1742,
ADR-0044). ``plan`` reports the installed version over SSH; ``apply`` installs the declared
build after the ansible pass. See ``docs/providers/openwrt.md#glinet-tailscale-version``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Self, override

import yaml

from infrafoundry.core.certs.install import CertificateTarget
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.core.certs.target_lookup import installed_certificates
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError, SchemaValidationError
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_instances import qualified_provider_id
from infrafoundry.core.provider_mixins import (
    ResourceGrouperMixin,
    TemplateRendererMixin,
    TerraformGeneratorMixin,
)
from infrafoundry.core.requirements.models import CollectionRequirement
from infrafoundry.core.transient import Endpoint
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.core.validation import ValidationReport

from .components._managed import managed_index
from .components.playbook import PLAYBOOK_NAME, build_playbook, dump_playbook, uses_modules
from .components.results import (
    OpenWrtRunResult,
    RunSpec,
    interpret,
    parse_output,
)
from .devices import device_label, device_settings
from .glinet.certificate import GlinetCertificateInstaller, served_sha256
from .glinet.firmware import (
    FIRMWARE_ADDRESS_PREFIX,
    FIRMWARE_TYPE,
    check_firmware,
    plan_line,
)
from .glinet.rpc import GlinetRpcClient
from .glinet.settings import DEFAULT_WEB_PORT, load_web_settings
from .glinet.tailscale import (
    TAILSCALE_ADDRESS_PREFIX,
    TAILSCALE_TYPE,
    SubprocessSsh,
    TailscaleError,
    TailscaleInstaller,
    is_tailnet_address,
    ssh_refusals,
)
from .glinet.tailscale_release import default_release_source
from .glinet.targets import device_provider_id, target_matches_device
from .host_keys import known_hosts_line, pinned_options_string
from .schema import SPECS, Desired, check_resources, desired_from_resources
from .settings import PROVIDER_NAME, OpenWrtSettings, load_settings
from .ucode_modules import (
    PACKAGES,
    SshTransport,
    UcodeModulesError,
    install_packages,
    probe_modules,
)
from .validator import COLLECTION, OpenWrtValidator

INVENTORY_HOST = "openwrt"
KNOWN_HOSTS_NAME = "known_hosts"
ANSIBLE_CFG = (
    "[defaults]\n"
    "host_key_checking = True\n"
    "retry_files_enabled = False\n"
    "\n"
    "[ssh_connection]\n"
    "pipelining = True\n"
    "transfer_method = smart\n"
)

Mode = Literal["apply", "destroy"]


@dataclass
class RenderedRun:
    """The files written for one run and what they ask the device to do."""

    ansible_dir: Path
    settings: OpenWrtSettings
    spec: RunSpec
    tags: list[str] = field(default_factory=list)

    @property
    def playbook(self) -> str:
        """The playbook file name inside ``ansible_dir``."""
        return PLAYBOOK_NAME


class OpenWrtProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
):
    """Provider for one OpenWrt device, managed over SSH with Ansible.

    With ``provider_settings.openwrt.devices`` declared, each extra device is another
    instance named ``openwrt@<device>``.
    """

    renders_terraform_backend = False

    def __init__(self, config_dir: Path, output_dir: Path, device: str | None = None) -> None:
        """Initialize the OpenWrt provider.

        Args:
            config_dir: Configuration directory.
            output_dir: Base output directory.
            device: Device name for a non-primary instance (``openwrt@<device>``).
        """
        super().__init__(qualified_provider_id(PROVIDER_NAME, device), config_dir, output_dir)
        self._setup_template_environment()
        self._label_cache: dict[str, str | None] = {}

    def spawn_instance(self, name: str) -> Self:
        """Return a provider for the named device instance (#1656).

        Args:
            name: Device name from ``provider_settings.openwrt.devices``.

        Returns:
            A new provider named ``openwrt@<name>`` sharing this provider's directories.
        """
        instance = type(self)(self.config_dir, self.base_output_dir, device=name)
        current = getattr(self, "_current_environment", None)
        if current:
            instance.set_environment(current)
        return instance

    def device_label(self, env_name: str) -> str | None:
        """Return the device name for output labels, or ``None`` for a flat config (#1656).

        Duck-typed hook read by ``OpenWrtAnsibleRunner``. The result is cached per environment.

        Args:
            env_name: Environment whose settings declare the devices.
        """
        if env_name not in self._label_cache:
            from infrafoundry.core.config import ConfigManager

            try:
                env_config = ConfigManager(self.config_dir).load_environment(env_name)
            except (FileNotFoundError, OSError):
                label = None
            else:
                label = device_label(env_config, self.name)
            self._label_cache[env_name] = label
        return self._label_cache[env_name]

    def _run_labelled(
        self,
        env_config: EnvironmentConfig,
        report: ValidationReport,
        checks: Callable[[OpenWrtValidator], None],
    ) -> None:
        """Run ``checks`` for this device, prefixing its new results with ``[<device>] ``."""
        validator = OpenWrtValidator(env_config, report, self.config_dir, provider_name=self.name)
        start = len(report.results)
        checks(validator)
        label = device_label(env_config, self.name)
        if label is None:
            return
        for result in report.results[start:]:
            result.message = f"[{label}] {result.message}"

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate an OpenWrt resource configuration (the schema checks do the work)."""
        return isinstance(config, dict)

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return [*SPECS, FIRMWARE_TYPE, TAILSCALE_TYPE]

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies; UCI stages and commits every type together."""
        return {name: [] for name in (*SPECS, FIRMWARE_TYPE, TAILSCALE_TYPE)}

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map each type to the pseudo prefix of the runner's outcome addresses."""
        types = {name: [f"openwrt_{spec.slug}"] for name, spec in SPECS.items()}
        types[FIRMWARE_TYPE] = [FIRMWARE_ADDRESS_PREFIX]
        types[TAILSCALE_TYPE] = [TAILSCALE_ADDRESS_PREFIX]
        return types

    @override
    def ansible_collection_requirements(self) -> tuple[CollectionRequirement, ...]:
        """Return the collection the generated playbooks use."""
        return (COLLECTION,)

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Check the controller tools and probe the device read-only."""
        self._run_labelled(env_config, report, lambda v: v.validate_connectivity())

    def validate_connectivity_for_resources(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Check the controller tools and probe the device, needing only what *resources* do.

        Args:
            resources: The provider's resources in scope.
            env_config: Environment configuration.
            report: Report to add results to.
        """
        self._run_labelled(env_config, report, lambda v: v.validate_connectivity(resources))

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run schema and settings checks."""
        self._run_labelled(env_config, report, lambda v: v.validate_references(resources))

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run schema and settings checks without touching the network."""
        self._run_labelled(env_config, report, lambda v: v.validate_offline(resources))

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Write an empty ``terraform {}`` block; the Ansible runner does the work."""
        self.prepare_terraform_generation(resources)
        self.render_and_write_terraform("openwrt/main.tf.j2", output_name="main.tf")

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Create the output directories; ``render_run`` writes the files per run."""
        self.ensure_directories()

    def generate_openwrt_ansible(self, resources: list[ResourceConfig]) -> None:
        """Dispatch hook for ``OpenWrtAnsibleRunner``; the runner renders each run itself."""

    def render_run(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        mode: Mode = "apply",
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> RenderedRun:
        """Write the inventory, ``ansible.cfg`` and ``openwrt.yml`` for one run.

        Args:
            env_name: Environment name.
            resources: This provider's resources.
            mode: ``apply`` stages the declared objects; ``destroy`` deletes them.
            add_only: Suppress deletes of managed rows that are no longer declared.
            managed_resources: Managed rows by type (ADR-0018).
            target_resources: Restrict to these resource names; implies add-only.

        Returns:
            The run's directory, settings, interpretation spec and ``--tags``.

        Raises:
            SchemaValidationError: If a resource is invalid.
            OpenWrtSettingsError: If the settings are missing or invalid.
        """
        settings = load_settings(self.config_dir, env_name, self.name)
        errors = [f.message for f in check_resources(resources, settings)]
        if errors:
            raise SchemaValidationError("OpenWrt configuration is invalid:\n" + "\n".join(errors))
        declared = desired_from_resources([r for r in resources if r.type in SPECS])
        targets = set(target_resources or ())
        selected = [d for d in declared if not targets or d.name in targets]
        index = managed_index(managed_resources, declared)
        spec = self._run_spec(mode, selected, index, add_only or bool(targets))
        self.ensure_directories()
        self._write_ansible_file("ansible.cfg", ANSIBLE_CFG)
        known_hosts = self._write_known_hosts(settings)
        self._write_ansible_file("inventory.yml", self._render_inventory(settings, known_hosts))
        play = build_playbook(settings, spec.items)
        self._write_ansible_file(PLAYBOOK_NAME, dump_playbook(play))
        tags = sorted({d.name for d in spec.items}) if targets else []
        spec.tags = tags
        return RenderedRun(self.ansible_dir, settings, spec, tags)

    @staticmethod
    def empty_result(run: RenderedRun) -> OpenWrtRunResult | None:
        """Return a no-op result when the run has nothing to stage, delete or forget.

        Duck-typed hook read by ``OpenWrtAnsibleRunner``: a device whose only resource is
        ``glinet.firmware`` needs no ansible pass (ADR-0036).

        Args:
            run: The result of :meth:`render_run`.

        Returns:
            An empty successful result, or ``None`` when the playbook has work to do.
        """
        spec = run.spec
        if spec.items or spec.forgotten or spec.forgotten_items:
            return None
        return OpenWrtRunResult()

    @staticmethod
    def _ucode_ssh(settings: OpenWrtSettings) -> SshTransport:
        """Return the ssh transport of the ucode module probe (replaced in tests)."""
        return SubprocessSsh(settings)

    def missing_ucode_packages(self, run: RenderedRun, *, purpose: str = "apply") -> list[str]:
        """Return the ucode module packages a run is missing and may install (#2143, ADR-0062).

        Duck-typed hook read by ``OpenWrtAnsibleRunner``. One read-only ssh probe; a run that
        renders no generic block, a device without ``ucode`` and an inconclusive probe all
        report nothing, so the run goes on as before.

        Args:
            run: The result of :meth:`render_run`.
            purpose: ``plan``, ``apply``, ``drift`` or ``destroy``.

        Returns:
            The missing packages, in a fixed order, to install before the run.

        Raises:
            UcodeModulesError: If modules are missing and the run may not install them: the
                setting is off, ``opkg`` is absent, or the purpose is drift or destroy.
        """
        if self.empty_result(run) is not None or not uses_modules(run.spec.items):
            return []
        state = probe_modules(self._ucode_ssh(run.settings))
        if state is None or not state.missing:
            return []
        names = ", ".join(state.missing)
        if purpose == "drift":
            raise UcodeModulesError(
                f"the device lacks the ucode modules ({names}); its drift cannot be checked "
                "until they are installed"
            )
        if purpose == "destroy":
            raise UcodeModulesError(
                f"the device lacks the ucode modules ({names}); run infra apply with "
                "install_ucode_modules: true, or install them by hand, then destroy again"
            )
        if not state.has_opkg:
            raise UcodeModulesError(
                f"the device lacks the ucode modules ({names}) and has no opkg; "
                "install them by hand"
            )
        if not run.settings.install_ucode_modules:
            raise UcodeModulesError(
                f"the device lacks the ucode modules ({names}); set install_ucode_modules: true "
                "under provider_settings.openwrt to let apply install them, or install them by hand"
            )
        return list(state.missing)

    @staticmethod
    def pending_packages_result(packages: list[str]) -> OpenWrtRunResult:
        """Return the plan result of a run that must install ``packages`` first."""
        return OpenWrtRunResult(pending_packages=[p for p in PACKAGES if p in packages])

    def install_ucode_packages(self, env_name: str, packages: list[str]) -> None:
        """Install the ucode module packages on this device and check they load (#2143).

        Raises:
            UcodeModulesError: If the install or the check afterwards fails.
        """
        settings = load_settings(self.config_dir, env_name, self.name)
        install_packages(self._ucode_ssh(settings), packages)

    def reachability_endpoint(self, env_name: str) -> Endpoint:
        """Return the SSH endpoint probed to tell whether a transient device is offline (#1753).

        Duck-typed hook read by :func:`infrafoundry.core.transient.provider_offline_reason`.

        Args:
            env_name: Environment name.

        Returns:
            The device's address, SSH port and connect timeout.
        """
        settings = load_settings(self.config_dir, env_name, self.name)
        return Endpoint(settings.address, settings.ssh_port, float(settings.connect_timeout))

    def firmware_plan_lines(
        self, env_name: str, resources: list[ResourceConfig]
    ) -> list[tuple[str, bool]]:
        """Check the router's firmware offer and return plan lines (ADR-0036).

        Duck-typed hook read by ``OpenWrtAnsibleRunner.plan``. It only reads: one login,
        one ``check_firmware_online``, one logout. A failure becomes a warning line so a
        router with its web UI down cannot block SSH configuration management.

        Args:
            env_name: Environment name.
            resources: This device's resources.

        Returns:
            ``(line, is_warning)`` pairs; empty when no ``glinet.firmware`` resource exists.
        """
        firmware = [r for r in resources if r.type == FIRMWARE_TYPE]
        if not firmware:
            return []
        name = firmware[0].name
        try:
            web = load_web_settings(self.config_dir, env_name, self.name)
            status = check_firmware(GlinetRpcClient(web))
        except (InfraFoundryError, OSError) as exc:
            return [(f"{FIRMWARE_TYPE} '{name}': firmware check failed: {exc}", True)]
        return [(plan_line(name, status, env_name), False)]

    def _tailscale_installer(self, env_name: str) -> TailscaleInstaller:
        """Return the installer for this device (replaced in tests)."""
        settings = load_settings(self.config_dir, env_name, self.name)
        return TailscaleInstaller(SubprocessSsh(settings), default_release_source())

    def tailscale_plan(
        self, env_name: str, resources: list[ResourceConfig]
    ) -> tuple[list[str], int]:
        """Report the Tailscale version change of this device (#1742, ADR-0044).

        Duck-typed hook read by ``OpenWrtAnsibleRunner.plan``. It reads over SSH and queries
        GitHub only when a change is pending; it never writes.

        Args:
            env_name: Environment name.
            resources: This device's ``glinet.tailscale`` resources.

        Returns:
            ``(plan lines, number of pending changes)``.

        Raises:
            InfraFoundryError: If the version cannot be read or the declared one cannot be
                installed (no release, no asset, too little flash, Tailscale missing ...).
        """
        mine = [r for r in resources if r.type == TAILSCALE_TYPE]
        if not mine:
            return [], 0
        entry = self._tailscale_installer(env_name).plan(mine[0])
        return [entry.line, *entry.extra], entry.changes

    def tailscale_refusals(self, env_name: str, resources: list[ResourceConfig]) -> list[str]:
        """Return the refusals for turning Tailscale SSH off over the tailnet (#1746).

        Duck-typed hook read by ``OpenWrtAnsibleRunner`` before it plans or applies. It reads
        the settings only; there is no SSH call.

        Args:
            env_name: Environment name.
            resources: This device's ``glinet.tailscale`` resources.

        Returns:
            One message per refused resource; empty when the run may go on.
        """
        mine = [r for r in resources if r.type == TAILSCALE_TYPE]
        if not mine:
            return []
        settings = load_settings(self.config_dir, env_name, self.name)
        return ssh_refusals(mine, settings.address)

    def tailscale_apply(
        self, env_name: str, resources: list[ResourceConfig], managed_names: set[str]
    ) -> list[ResourceOutcome]:
        """Install the declared Tailscale version (#1742, ADR-0044).

        Duck-typed hook read by ``OpenWrtAnsibleRunner.apply``, called after a successful
        ansible pass. A matching version makes no download and no write.

        Args:
            env_name: Environment name.
            resources: This device's ``glinet.tailscale`` resources.
            managed_names: Names of ``glinet.tailscale`` rows InfraFoundry already manages.

        Returns:
            One outcome per resource: ``update`` for a managed one, else ``create``.

        Raises:
            InfraFoundryError: If the install fails; the message says what was kept.
        """
        mine = [r for r in resources if r.type == TAILSCALE_TYPE]
        outcomes: list[ResourceOutcome] = []
        if not mine:
            return outcomes
        refusals = self.tailscale_refusals(env_name, mine)
        if refusals:
            raise TailscaleError("; ".join(refusals))
        address = load_settings(self.config_dir, env_name, self.name).address
        over_tailnet = is_tailnet_address(address)
        installer = self._tailscale_installer(env_name)
        for resource in mine:
            installer.install(resource, over_tailnet=over_tailnet)
            action = "update" if resource.name in managed_names else "create"
            outcomes.append(
                ResourceOutcome(
                    f"{TAILSCALE_ADDRESS_PREFIX}.{resource.name}", action, resource.name
                )
            )
        return outcomes

    @staticmethod
    def tailscale_destroy_outcomes(resources: list[ResourceConfig]) -> list[ResourceOutcome]:
        """Return ``delete`` outcomes for ``glinet.tailscale`` resources; the binary stays.

        Duck-typed hook read by ``OpenWrtAnsibleRunner.destroy``.
        """
        return [
            ResourceOutcome(f"{TAILSCALE_ADDRESS_PREFIX}.{r.name}", "delete", r.name)
            for r in resources
            if r.type == TAILSCALE_TYPE
        ]

    def _device_context(self, env_name: str, device: str | None) -> tuple[OpenWrtSettings, int]:
        """Return the SSH settings and the web port of the device a certificate target names.

        Raises:
            CertificateInstallError: If the device is not declared or its settings are unusable.
        """
        from infrafoundry.core.config import ConfigManager

        try:
            env_config = ConfigManager(self.config_dir).load_environment(env_name)
            raw = env_config.provider_settings.get(PROVIDER_NAME) if env_config else None
            provider_id = device_provider_id(raw, device)
            settings = load_settings(self.config_dir, env_name, provider_id)
        except CertificateInstallError:
            raise
        except InfraFoundryError as exc:
            raise CertificateInstallError(f"openwrt settings are unusable: {exc}") from None
        merged = device_settings(raw, provider_id) or {}
        port = merged.get("web_port", DEFAULT_WEB_PORT)
        web_port = (
            port if isinstance(port, int) and not isinstance(port, bool) else DEFAULT_WEB_PORT
        )
        return settings, web_port

    def install_certificate(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        """Install an ACME certificate on a GL.iNet router over SSH and verify it (#1687).

        Args:
            target: The resolved install target; ``env`` names the environment whose
                ``provider_settings.openwrt`` reach the router, ``device`` the entry.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never logged.

        Raises:
            CertificateInstallError: If the install fails, the device is not declared, or
                the router is not a GL.iNet firmware. The message holds no key material.
        """
        if not target.env:
            raise CertificateInstallError("the install target carries no environment name")
        settings, web_port = self._device_context(target.env, target.device)
        GlinetCertificateInstaller(settings, web_port).install(target, cert_pem, chain_pem, key_pem)

    def serves_certificate(self, target: CertificateTarget, expected_sha256: str) -> bool:
        """Return whether the router serves the certificate with this SHA-256 (#1687).

        Reads only: one TLS handshake, no login and no SSH.

        Args:
            target: The resolved install target (``env`` is set).
            expected_sha256: SHA-256 of the installed leaf certificate's DER.

        Raises:
            CertificateInstallError: If the device's settings are unusable.
            OSError: If the router cannot be reached.
        """
        if not target.env:
            raise CertificateInstallError("the install target carries no environment name")
        settings, web_port = self._device_context(target.env, target.device)
        server_name = target.verify_server_name
        if not server_name:
            return True
        port = target.verify_port or web_port
        return served_sha256(settings.address, port, server_name) == expected_sha256

    def certificate_plan_lines(self, env_name: str) -> list[tuple[str, bool]]:
        """Warn when this router serves another certificate than the installed one (#1687).

        Duck-typed hook read by ``OpenWrtAnsibleRunner.plan``. One TLS handshake per
        certificate installed on this device; it never raises.

        Args:
            env_name: Environment name.

        Returns:
            ``(line, True)`` pairs for a mismatch or a failed check; empty when all match.
        """
        from infrafoundry.core.config import ConfigManager

        try:
            manager = ConfigManager(self.config_dir)
            env_config = manager.load_environment(env_name)
            raw = env_config.provider_settings.get(PROVIDER_NAME) if env_config else None
            installed = installed_certificates(
                manager.get_all_resources_all_providers(env_name),
                PROVIDER_NAME,
                match=lambda t: target_matches_device(t, raw, self.name),
            )
        except (InfraFoundryError, OSError) as exc:
            return [(f"certificate check failed: {exc}", True)]
        lines: list[tuple[str, bool]] = []
        for item in installed:
            target = replace(item.target, env=env_name)
            try:
                served = self.serves_certificate(target, item.sha256)
            except (InfraFoundryError, OSError) as exc:
                lines.append(
                    (
                        f"certificate '{item.name}': could not check what the router serves: "
                        f"{exc.__class__.__name__}",
                        True,
                    )
                )
                continue
            if not served:
                lines.append(
                    (
                        f"certificate '{item.name}': the router serves a different certificate "
                        f"than the installed one; run 'foundry certs renew --env {env_name}' "
                        "to install it again",
                        True,
                    )
                )
        return lines

    @staticmethod
    def _run_spec(mode: Mode, selected: list[Desired], index: Any, add_only: bool) -> RunSpec:
        if mode == "destroy":
            items = [
                Desired(d.spec, d.name, d.key, {}, absent=True)
                for d in selected
                if d.spec.deletable
            ]
            return RunSpec(
                mode=mode,
                items=items,
                managed_names=index.names,
                forgotten_items=[d for d in selected if not d.spec.deletable],
            )
        items = list(selected)
        removal_names: set[str] = set()
        forgotten = []
        if not add_only:
            items.extend(index.removals)
            removal_names = {r.name for r in index.removals}
            forgotten = list(index.forgotten)
        return RunSpec(
            mode=mode,
            items=items,
            managed_names=index.names,
            removal_names=removal_names,
            forgotten=forgotten,
        )

    def _write_known_hosts(self, settings: OpenWrtSettings) -> Path | None:
        """Write the pinned ``known_hosts`` next to the inventory, or remove a stale one.

        Returns:
            The file's absolute path, or None when no host key is recorded for the device.
        """
        path = Path(self.ansible_dir) / KNOWN_HOSTS_NAME
        if not settings.ssh_host_key:
            path.unlink(missing_ok=True)
            return None
        path.write_text(known_hosts_line(settings.address, settings.ssh_host_key) + "\n")
        path.chmod(0o600)
        return path.resolve()

    @staticmethod
    def _render_inventory(settings: OpenWrtSettings, known_hosts: Path | None = None) -> str:
        """Render the inventory; it holds the address, port, user and key path only.

        Every connection checks the device's host key under the settings address
        (``HostKeyAlias``), so the reconnect after a management-address change is
        checked against the same known key instead of failing on an unknown host. With a
        recorded key the check is strict against the pinned ``known_hosts`` file alone.
        """
        entry: dict[str, Any] = {
            "ansible_host": settings.address,
            "ansible_port": settings.ssh_port,
            "ansible_user": settings.ssh_user,
            "ansible_ssh_common_args": (
                pinned_options_string(known_hosts, settings.address)
                if known_hosts is not None
                else f"-o HostKeyAlias={settings.address}"
            ),
        }
        if settings.ssh_private_key_file:
            entry["ansible_ssh_private_key_file"] = settings.ssh_private_key_file
        return yaml.safe_dump({"all": {"hosts": {INVENTORY_HOST: entry}}}, sort_keys=False)

    @staticmethod
    def parse_run(
        raw: str, run: RenderedRun, *, check: bool, resolve: Any = None
    ) -> OpenWrtRunResult:
        """Interpret the JSON output of a run.

        Args:
            raw: Captured stdout of ``ansible-playbook`` with the JSON callback.
            run: The result of :meth:`render_run` for the run.
            check: True for a check-mode pass.
            resolve: Resolver for the settings address, replaced in tests.

        Raises:
            ResultsError: If the output is not the JSON document.
        """
        return interpret(
            parse_output(raw), run.spec, address=run.settings.address, check=check, resolve=resolve
        )

    @staticmethod
    def deletable_types() -> set[str]:
        """Return the resource types the provider can delete."""
        return {name for name, spec in SPECS.items() if spec.deletable}


def register_cli(provider_group: Any) -> None:
    """Attach the OpenWrt subcommands to the ``foundry provider openwrt`` group.

    Args:
        provider_group: The Click group created for this provider.
    """
    # Imported here so that importing the provider does not pull in the CLI code.
    from .glinet.cli import openwrt as openwrt_cli_group

    for name, command in openwrt_cli_group.commands.items():
        provider_group.add_command(command, name=name)


def register() -> Any:
    """Return provider metadata for plugin discovery (the ``infrafoundry.providers`` entry point).

    Returns:
        A ``ProviderMetadata`` describing the OpenWrt provider.
    """
    from infrafoundry.providers.plugin_type import ProviderMetadata

    return ProviderMetadata(
        name="openwrt",
        version="0.1.0",
        description="OpenWrt provider",
        provider_class=OpenWrtProvider,
        resource_types=[*SPECS, FIRMWARE_TYPE, TAILSCALE_TYPE],
        cli_registration=register_cli,
    )
