"""Validation for the OpenWrt provider: schema, settings and device connectivity."""

from __future__ import annotations

import shutil
import subprocess  # nosec B404  # required for the read-only ssh probe
from collections.abc import Callable, Mapping
from pathlib import Path

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InfraFoundryError, SecretError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.requirements.checker import check_collection, installed_collections
from infrafoundry.core.requirements.models import CollectionRequirement
from infrafoundry.core.validation import ValidationReport

from .devices import device_settings, validate_devices_settings
from .glinet.firmware import FIRMWARE_TYPE, check_firmware_resources
from .glinet.settings import web_settings_problems
from .glinet.tailscale import TAILSCALE_TYPE, check_tailscale_resources
from .host_keys import (
    device_key_name,
    is_host_key_failure,
    pinned_failure_hint,
    pinned_known_hosts,
    pinned_ssh_options,
    secrets_path,
    stored_host_key,
)
from .schema import SPECS, check_resources, needs_generic_uci
from .settings import (
    PROVIDER_NAME,
    OpenWrtSettings,
    OpenWrtSettingsError,
    device_where,
    load_settings,
    settings_from_mapping,
)
from .ucode_modules import MODULE_PROBE, parse_modules

COLLECTION = CollectionRequirement("community.openwrt", ">=1.11.0")
ANSIBLE_BINARY = "ansible-playbook"
UCODE_OK = "INFRAFOUNDRY_UCODE_OK"
OUI_HTTPD_OK = "INFRAFOUNDRY_OUI_HTTPD_OK"
PROBE_COMMAND = (
    f"ubus -v list uci; if test -x /usr/bin/ucode; then echo {UCODE_OK}; fi; "
    f"if uci -q get oui-httpd.main >/dev/null 2>&1; then echo {OUI_HTTPD_OK}; fi; "
    f"{MODULE_PROBE}"
)
"""Read-only: lists the ``uci`` ubus object, checks for ``ucode`` (the modules need it), for the
GL.iNet ``oui-httpd.main`` section and for the ucode modules ``fs``, ``uci`` and ``ubus``."""

Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]
Which = Callable[[str], str | None]
CollectionsLookup = Callable[[], Mapping[str, str] | None]


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # list argv, no shell (B603 is skipped project-wide)
        argv, capture_output=True, text=True, check=False, timeout=60
    )


def ssh_argv(
    settings: OpenWrtSettings,
    remote_cmd: str,
    host_key_alias: str | None = None,
    *,
    no_auth: bool = False,
    known_hosts: Path | None = None,
) -> list[str]:
    """Build the ssh command for one fixed remote command.

    Host-key checking stays on and the address follows ``--`` so it is never an option.

    Args:
        settings: Device settings.
        remote_cmd: A fixed command string from this module.
        host_key_alias: When set, the host key is checked strictly under this alias (the
            firmware upgrade's post-reboot probe uses the settings address).
        no_auth: Switch authentication off (``PreferredAuthentications=none``) and pass no
            identity file, so the connection verifies the host key and nothing else.
        known_hosts: A pinned ``known_hosts`` file holding the device's recorded key. The
            connection then checks strictly against it alone, under the settings address.
            Without it the argv is unchanged.
    """
    argv = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={settings.connect_timeout}"]
    if known_hosts is not None:
        argv += pinned_ssh_options(known_hosts, settings.address)
    elif host_key_alias:
        argv += ["-o", "StrictHostKeyChecking=yes", "-o", f"HostKeyAlias={host_key_alias}"]
    if no_auth:
        argv += ["-o", "PreferredAuthentications=none"]
    argv += ["-p", str(settings.ssh_port)]
    if settings.ssh_private_key_file and not no_auth:
        argv += ["-i", settings.ssh_private_key_file]
    argv += ["-l", settings.ssh_user]
    return [*argv, "--", settings.address, remote_cmd]


class OpenWrtValidator:
    """Validates OpenWrt resources and the device connection for ``infra doctor``."""

    def __init__(
        self,
        env_config: EnvironmentConfig,
        report: ValidationReport,
        config_dir: Path | None = None,
        *,
        run: Runner | None = None,
        which: Which | None = None,
        collections_lookup: CollectionsLookup = installed_collections,
        provider_name: str = PROVIDER_NAME,
        env_name: str | None = None,
    ) -> None:
        """Initialize the validator.

        Args:
            env_config: Environment configuration.
            report: Report to add findings to.
            config_dir: Configuration directory, to load the connection settings.
            run: Runs the ssh probe; replaced in tests.
            which: Locates ``ansible-playbook``; replaced in tests.
            collections_lookup: Returns installed Ansible collections; replaced in tests.
            provider_name: ``openwrt`` or ``openwrt@<device>``: the device this validates.
            env_name: Environment name, to find the host key in a secret backend (#1868);
                the environment config's own name by default.
        """
        self.provider_name = provider_name
        self.env_name = env_name or env_config.name
        self.env_config = env_config
        self.report = report
        self.config_dir = config_dir
        self._run: Runner = run or _run
        self._which: Which = which or shutil.which
        self._collections_lookup = collections_lookup

    def validate_offline(self, resources: list[ResourceConfig]) -> None:
        """Check schema and settings; no network.

        Args:
            resources: Resources to validate; only OpenWrt types are checked.
        """
        if self.provider_name == PROVIDER_NAME:
            # The shape of the devices map is reported once, on the primary.
            raw_all = self.env_config.provider_settings.get(PROVIDER_NAME)
            for message in validate_devices_settings(
                raw_all if isinstance(raw_all, dict) else None
            ):
                self.report.add_check("openwrt_devices_settings", False, message)
        settings = self._settings_from_env()
        for finding in check_resources(resources, settings):
            self.report.add_check(
                check_name=f"openwrt_schema_{finding.resource}",
                passed=False,
                message=finding.message,
                level=finding.level,
            )
        if settings is not None:
            self._check_host_key()
        self._check_firmware(resources)
        for finding in check_tailscale_resources(resources):
            self.report.add_check(
                check_name=f"openwrt_schema_{finding.resource}",
                passed=False,
                message=finding.message,
                level=finding.level,
            )

    def _check_host_key(self) -> None:
        """Report a malformed recorded host key; note a valid one."""
        raw = self.env_config.provider_settings.get(PROVIDER_NAME) or {}
        name = device_key_name(raw if isinstance(raw, dict) else None, self.provider_name)
        try:
            key = stored_host_key(self.env_config, self.env_name, name)
        except (ValueError, SecretError) as exc:
            self.report.add_check("openwrt_host_key", False, str(exc))
            return
        if key is not None:
            self.report.add_check(
                "openwrt_host_key", True, f"host key pinned from {secrets_path(name)}"
            )

    def _check_firmware(self, resources: list[ResourceConfig]) -> None:
        """Check the ``glinet.firmware`` resources and, if present, the device's web settings."""
        mine = [r for r in resources if r.type == FIRMWARE_TYPE]
        if not mine:
            return
        for finding in check_firmware_resources(mine):
            self.report.add_check(
                check_name=f"openwrt_schema_{finding.resource}",
                passed=False,
                message=finding.message,
                level=finding.level,
            )
        raw = self.env_config.provider_settings.get(PROVIDER_NAME) or {}
        if validate_devices_settings(raw if isinstance(raw, dict) else None):
            return  # reported as openwrt_devices_settings
        merged = device_settings(raw, self.provider_name)
        if not merged:
            return  # reported as openwrt_settings
        where = device_where(raw, self.provider_name)
        for problem in web_settings_problems(dict(merged), where):
            self.report.add_check("openwrt_firmware_settings", False, problem)

    def _settings_from_env(self) -> OpenWrtSettings | None:
        raw = self.env_config.provider_settings.get(PROVIDER_NAME) or {}
        if validate_devices_settings(raw if isinstance(raw, dict) else None):
            return None  # reported as openwrt_devices_settings
        merged = device_settings(raw, self.provider_name)
        if merged is not None and not merged and raw:
            self.report.add_check(
                "openwrt_settings",
                False,
                f"device '{self.provider_name}' is not declared under "
                "provider_settings.openwrt.devices",
            )
            return None
        try:
            return settings_from_mapping(dict(merged or {}), device_where(raw, self.provider_name))
        except OpenWrtSettingsError as exc:
            self.report.add_check("openwrt_settings", False, str(exc))
            return None

    def validate_references(self, resources: list[ResourceConfig]) -> None:
        """Run the offline checks; the provider has no cross-resource references to resolve."""
        self.validate_offline(resources)

    def validate_connectivity(self, resources: list[ResourceConfig] | None = None) -> None:
        """Check the tools on the controller, then probe the device read-only.

        Args:
            resources: The resources in scope. Without them ucode and the ubus rollback are
                always required; with them only when a resource needs the modules.
        """
        generic = True
        allowlist = False
        reason = "only plain uci resources are declared"
        if resources is not None:
            types = [r.type for r in resources]
            generic = needs_generic_uci(types)
            allowlist = any(t in SPECS and SPECS[t].plain_uci for t in types)
            if types and all(t == TAILSCALE_TYPE for t in types):
                generic = False  # the version is read and installed over plain ssh
                reason = "only glinet.tailscale resources are declared"
        if self._which(ANSIBLE_BINARY) is None:
            self.report.add_check(
                "openwrt_ansible", False, f"{ANSIBLE_BINARY} is not on PATH; install ansible"
            )
        status = check_collection(COLLECTION, (), self._collections_lookup(), ())
        self.report.add_check(
            "openwrt_collection",
            status.satisfied,
            f"{COLLECTION.name}{COLLECTION.version} installed ({status.installed})"
            if status.satisfied
            else f"{COLLECTION.name}{COLLECTION.version}: {status.problem}; run foundry deps sync",
        )
        try:
            settings = self._load()
        except InfraFoundryError as exc:
            self.report.add_check("openwrt_connectivity", False, str(exc))
            return
        try:
            with pinned_known_hosts(settings) as known_hosts:
                result = self._run(ssh_argv(settings, PROBE_COMMAND, known_hosts=known_hosts))
        except (OSError, subprocess.SubprocessError) as exc:
            self.report.add_check("openwrt_connectivity", False, f"ssh probe failed: {exc}")
            return
        if result.returncode != 0:
            message = f"ssh probe exited {result.returncode}: {result.stderr.strip()[:200]}"
            if settings.ssh_host_key and is_host_key_failure(result.stderr):
                message += f". {pinned_failure_hint(settings)}"
            self.report.add_check("openwrt_connectivity", False, message)
            return
        self.report.add_check("openwrt_connectivity", True, "device reachable over ssh")
        listing = result.stdout
        has_apply = "apply" in listing and "rollback" in listing and "confirm" in listing
        if generic:
            self.report.add_check(
                "openwrt_ubus_rollback",
                has_apply,
                "ubus uci apply with rollback and confirm available"
                if has_apply
                else "the device's ubus uci object lacks apply with rollback or confirm",
            )
            self._check_ucode(listing, settings)
        else:
            self.report.add_check("openwrt_ubus_rollback", True, f"not needed: {reason}")
            self.report.add_check("openwrt_ucode", True, f"not needed: {reason}")
        if allowlist:
            self.report.add_check(
                "openwrt_oui_httpd",
                OUI_HTTPD_OK in listing,
                "oui-httpd.main present"
                if OUI_HTTPD_OK in listing
                else "the device has no oui-httpd.main section (not a GL.iNet firmware); "
                "glinet.host_allowlist needs it",
            )

    def _check_ucode(self, listing: str, settings: OpenWrtSettings) -> None:
        """Report ``ucode`` and, when it runs, the modules that do not load (#2143)."""
        if UCODE_OK not in listing:
            self.report.add_check(
                "openwrt_ucode",
                False,
                "/usr/bin/ucode is missing; the community.openwrt modules need it",
            )
            return
        state = parse_modules(listing)
        if state is None or not state.missing:
            self.report.add_check("openwrt_ucode", True, "ucode present")
            return
        names = ", ".join(state.missing)
        if not state.has_opkg:
            hint = "opkg is not on the device, install them by hand"
        elif settings.install_ucode_modules:
            hint = "infra apply installs them with opkg (install_ucode_modules is on)"
        else:
            hint = "set install_ucode_modules: true under provider_settings.openwrt to let apply "
            hint += "install them, or install them by hand"
        self.report.add_check(
            "openwrt_ucode", False, f"ucode modules do not load, missing {names}; {hint}"
        )

    def _load(self) -> OpenWrtSettings:
        if self.config_dir is None:
            raise InfraFoundryError("openwrt: no config directory to load settings from")
        return load_settings(self.config_dir, self.env_config.name, self.provider_name)
