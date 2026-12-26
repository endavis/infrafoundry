"""Host provider: configures machines that already exist and that no provider creates.

InfraFoundry never creates or deletes the machine. ``infra apply`` writes an Ansible
inventory under ``generated/<env>/ansible/host/`` and ``HostRunner`` runs the
host's playbooks (static routes, Tailscale enrollment) against it; ``infra destroy`` only
forgets the host in the state database (ADR-0022).
"""

from __future__ import annotations

import copy
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, override

import yaml

from infrafoundry.core.certs.install import (
    CertificateTarget,
    Fetch,
    JumpFetch,
    fetch_served_der,
    fetch_served_der_via_jumphost,
)
from infrafoundry.core.certs.keys import der_sha256
from infrafoundry.core.certs.ssh_installer import SshCertificateInstaller
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import OutputReferenceError, SchemaValidationError
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_mixins import (
    ResourceGrouperMixin,
    TemplateRendererMixin,
    TerraformGeneratorMixin,
)
from infrafoundry.core.tailscale import process_tailscale_config
from infrafoundry.core.terraform_outputs import PLACEHOLDER, resolve_output_values
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.secrets.environment import SecretRefLookup
from infrafoundry.secrets.resolver import is_secret_uri

from .schema import (
    DEFAULT_SSH_PORT,
    ansible_output_refs,
    ansible_vars,
    check_hosts,
    host_routes,
    is_local,
    tailscale_auth_ref,
)
from .validator import HostValidator

logger = logging.getLogger(__name__)

ENROLLMENT_PLAYBOOK = "tailscale.yml"
"""Name of the generated Tailscale enrollment playbook."""

ROUTES_PLAYBOOK = "routes.yml"
"""Name of the generated static routes playbook."""


@dataclass(frozen=True)
class HostRun:
    """The playbooks to run against one host, in order."""

    name: str
    playbooks: tuple[str, ...]
    tailscale_auth_ref: str | None = None
    enrollment_playbook: str | None = None
    ansible_vars: tuple[tuple[str, Any], ...] = ()
    """The host's ``ansible.vars`` as ordered ``(name, value-or-reference)`` pairs."""
    routes_playbook: str | None = None
    """The generated static routes playbook; set when the host declares ``routes``."""


class HostProvider(
    ProviderBase,
    TemplateRendererMixin,
    ResourceGrouperMixin,
    TerraformGeneratorMixin,
):
    """Provider for existing hosts; generates an Ansible inventory, never creates the machine."""

    renders_terraform_backend = False

    def __init__(self, config_dir: Path, output_dir: Path) -> None:
        """Initialize the host provider."""
        super().__init__("host", config_dir, output_dir)
        self._last_hosts: list[ResourceConfig] = []
        self._certificate_installer = SshCertificateInstaller()
        self._fetch: Fetch = fetch_served_der
        self._jump_fetch: JumpFetch = fetch_served_der_via_jumphost
        self._setup_template_environment()

    @override
    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate a host resource configuration."""
        return "name" in config

    @override
    def get_resource_types(self) -> list[str]:
        """Get supported resource types."""
        return ["host"]

    @override
    def get_dependencies(self) -> dict[str, list[str]]:
        """Get resource dependencies (none)."""
        return {"host": []}

    @override
    def get_terraform_resource_types(self) -> dict[str, list[str]]:
        """Map ``host`` to a pseudo prefix so lifecycle events match ``host.<name>`` outcomes."""
        return {"host": ["host"]}

    @property
    def repo_root(self) -> Path:
        """The config repo root; ``config_dir`` is ``<repo>/envs``."""
        return self.config_dir.parent

    @override
    def validate_connectivity(
        self, env_config: EnvironmentConfig, report: ValidationReport
    ) -> None:
        """Check that ``ansible-playbook`` is installed."""
        HostValidator(env_config, report, repo_root=self.repo_root).validate_connectivity()

    @override
    def validate_references(
        self,
        resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run schema, secret-reference and SSH reachability checks."""
        HostValidator(env_config, report, repo_root=self.repo_root).validate_references(resources)

    def validate_offline(
        self,
        resources: list[ResourceConfig],
        reference_resources: list[ResourceConfig],
        env_config: EnvironmentConfig,
        report: ValidationReport,
    ) -> None:
        """Run schema and secret-reference checks; the SSH probe stays doctor-only (#1433)."""
        HostValidator(env_config, report, repo_root=self.repo_root).validate_offline(resources)

    def _validate_resources(self, resources: list[ResourceConfig]) -> None:
        """Raise when any host fails its schema checks.

        Raises:
            SchemaValidationError: If a finding is at ERROR level.
        """
        errors = [
            f.message
            for f in check_hosts(resources, self.repo_root)
            if f.level == ValidationLevel.ERROR
        ]
        if errors:
            raise SchemaValidationError("Host configuration is invalid:\n" + "\n".join(errors))

    @override
    def generate_terraform(self, resources: list[ResourceConfig]) -> None:
        """Write an empty ``terraform {}`` block; Terraform has nothing to manage on a host."""
        self.prepare_terraform_generation(resources)
        self.render_and_write_terraform("host/main.tf.j2", output_name="main.tf")

    @override
    def generate_ansible(self, resources: list[ResourceConfig]) -> None:
        """Create the output directories; ``generate_host`` writes the files."""
        self.ensure_directories()

    def generate_host(self, resources: list[ResourceConfig]) -> None:
        """Write the inventory, ``ansible.cfg`` and the Tailscale enrollment playbook.

        Args:
            resources: All provider resources for the environment.

        Raises:
            SchemaValidationError: If a host is invalid.
        """
        hosts = [r for r in resources if r.type == "host"]
        self._validate_resources(hosts)
        self._last_hosts = hosts
        self.ensure_directories()

        roles_dir = self.repo_root / "roles"
        self._write_ansible_file(
            "ansible.cfg",
            self.render_template("host/ansible.cfg.j2", {"roles_path": str(roles_dir.resolve())}),
        )
        self._write_ansible_file("inventory.yml", self._render_inventory(hosts))

        enrollment = self.ansible_dir / ENROLLMENT_PLAYBOOK
        if any((h.config or {}).get("tailscale") is not None for h in hosts):
            self._write_ansible_file(
                ENROLLMENT_PLAYBOOK, self.render_template("host/tailscale.yml.j2", {})
            )
        elif enrollment.exists():
            enrollment.unlink()

        routes = self.ansible_dir / ROUTES_PLAYBOOK
        if any("routes" in (h.config or {}) for h in hosts):
            self._write_ansible_file(
                ROUTES_PLAYBOOK, self.render_template("host/routes.yml.j2", {})
            )
        elif routes.exists():
            routes.unlink()

    def _render_inventory(self, hosts: list[ResourceConfig]) -> str:
        """Render the Ansible inventory; holds no secret value or reference."""
        all_hosts: dict[str, dict[str, Any]] = {}
        groups: dict[str, dict[str, dict[str, Any]]] = {}
        for host in hosts:
            config = host.config
            entry: dict[str, Any]
            if is_local(host):
                entry = {"ansible_connection": "local"}
            else:
                entry = {
                    "ansible_host": config["address"],
                    "ansible_port": config.get("ssh_port", DEFAULT_SSH_PORT),
                }
                if config.get("ssh_user"):
                    entry["ansible_user"] = config["ssh_user"]
                if config.get("ssh_private_key_file"):
                    entry["ansible_ssh_private_key_file"] = config["ssh_private_key_file"]
            module = process_tailscale_config(
                copy.deepcopy(host), base64_encode=False, require_ephemeral=False
            )
            if module is not None:
                entry["infrafoundry_tailscale"] = {
                    key: module[key]
                    for key in (
                        "hostname",
                        "enable_ssh",
                        "accept_dns",
                        "accept_routes",
                        "advertise_tags",
                        "advertise_routes",
                        "auth_mode",
                    )
                }
            if "routes" in config:
                entry["infrafoundry_routes"] = host_routes(host)
            all_hosts[host.name] = entry
            for group in config.get("groups", []):
                groups.setdefault(group, {})[host.name] = {}
        inventory: dict[str, Any] = {"all": {"hosts": all_hosts}}
        if groups:
            inventory["all"]["children"] = {g: {"hosts": members} for g, members in groups.items()}
        return yaml.safe_dump(inventory, sort_keys=False)

    def get_host_runs(self, names: list[str] | None = None) -> list[HostRun]:
        """Return what to run against each host, from the last ``generate_host``.

        Args:
            names: Restrict to these host names; ``None`` or empty means every host.
        """
        runs: list[HostRun] = []
        for host in self._last_hosts:
            if names and host.name not in names:
                continue
            ref = tailscale_auth_ref(host)
            playbooks: list[str] = []
            enrollment: str | None = None
            routes_playbook: str | None = None
            if "routes" in host.config:
                routes_playbook = str((self.ansible_dir / ROUTES_PLAYBOOK).resolve())
                playbooks.append(routes_playbook)
            if ref is not None:
                enrollment = str((self.ansible_dir / ENROLLMENT_PLAYBOOK).resolve())
                playbooks.append(enrollment)
            for playbook in (host.config.get("ansible") or {}).get("playbooks", []):
                playbooks.append(str((self.repo_root / playbook).resolve()))
            runs.append(
                HostRun(
                    host.name,
                    tuple(playbooks),
                    ref,
                    enrollment,
                    tuple(ansible_vars(host).items()),
                    routes_playbook,
                )
            )
        return runs

    @override
    def get_terraform_output_refs(self, resources: list[ResourceConfig] | None = None) -> list[str]:
        """Return the ``outputs.<provider>.<output>`` refs in the hosts' ``ansible.vars`` (#1817).

        Args:
            resources: Resources to scan; ``None`` uses the last generation's hosts.

        Returns:
            Ordered, de-duplicated output references.
        """
        source = self._last_hosts if resources is None else resources
        refs: list[str] = []
        for resource in source:
            if resource.type == "host":
                refs.extend(ansible_output_refs(resource))
        return list(dict.fromkeys(refs))

    def _iac_binary(self) -> str:
        """Return the path of the terraform or tofu binary the environment uses."""
        env_config = self._load_environment_config()
        tool = env_config.iac_tool.value if env_config is not None else "terraform"
        name = "tofu" if tool == "opentofu" else tool
        return shutil.which(name) or name

    def resolve_ansible_vars(self, run: HostRun, *, strict: bool) -> dict[str, Any]:
        """Resolve a host's ``ansible.vars`` into the values its playbooks receive.

        ``outputs.*`` references come from the producer's Terraform outputs, ``secret://``
        URIs from the secrets lookup, anything else is passed through.

        Args:
            run: The host run.
            strict: When True an unresolved reference raises; when False it gets a
                placeholder and a warning (plan).

        Returns:
            Variable name to value. Never logged.

        Raises:
            ValueError: If a reference does not resolve. The message names the variable
                and the reference, never a value.
        """
        resolved: dict[str, Any] = {}
        outputs = [
            v for _, v in run.ansible_vars if isinstance(v, str) and v.startswith("outputs.")
        ]
        output_values: dict[str, str] = {}
        if outputs:
            try:
                output_values = resolve_output_values(
                    outputs,
                    tool_path=self._iac_binary(),
                    terraform_root=self.terraform_dir.parent,
                    strict=strict,
                )
            except OutputReferenceError as exc:
                raise ValueError(f"Host '{run.name}' ansible.vars: {exc}") from None
            except OSError:
                raise ValueError(
                    f"Host '{run.name}' ansible.vars: the Terraform binary could not be run "
                    f"to read {', '.join(dict.fromkeys(outputs))}"
                ) from None
        for name, value in run.ansible_vars:
            if isinstance(value, str) and value.startswith("outputs."):
                resolved[name] = output_values[value]
            elif isinstance(value, str) and is_secret_uri(value):
                resolved[name] = self._resolve_var_secret(run.name, name, value, strict)
            else:
                resolved[name] = value
        return resolved

    def _resolve_var_secret(self, host: str, var: str, ref: str, strict: bool) -> str:
        """Return the value of a ``secret://`` reference; placeholder when lenient."""
        env_config = self._load_environment_config()
        problem = f"Host '{host}' ansible.vars.{var} secret '{ref}' does not resolve"
        try:
            if env_config is None:
                raise KeyError("no environment")
            with SecretRefLookup(env_config) as lookup:
                value = lookup.lookup(ref)
        except KeyError:
            value = None
        if value:
            return str(value)
        if strict:
            raise ValueError(problem)
        logger.warning("%s; using a placeholder for this command", problem)
        return PLACEHOLDER

    def install_certificate(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        """Install an ACME certificate and key on a host over SSH, then reload (#1682).

        Args:
            target: The resolved install target, with the host's SSH endpoint.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never logged.

        Raises:
            CertificateInstallError: If the install fails or the reload fails (the previous
                files are restored). The message holds no key material.
        """
        self._certificate_installer.install(target, cert_pem, chain_pem, key_pem)

    def serves_certificate(self, target: CertificateTarget, expected_sha256: str) -> bool:
        """Return whether the host serves the certificate with this SHA-256 (#1841).

        Reads only: one TLS handshake, through the jump host when the target has one.
        A target with no verify endpoint has nothing to probe and counts as serving it.
        A refused connection counts as not serving it: on a recreated VM the service never
        started because its certificate files are missing, so a reinstall is what starts it.
        A timeout or unreachable host stays unknown and raises.

        Args:
            target: The resolved install target, with the host's SSH endpoint.
            expected_sha256: SHA-256 of the installed leaf certificate's DER.

        Raises:
            OSError: If the host cannot be reached (``ssl.SSLError`` is a subclass).
        """
        if target.endpoint is None or target.verify_port is None or not target.verify_server_name:
            return True
        endpoint = target.endpoint
        try:
            if endpoint.jumphost:
                der = self._jump_fetch(
                    endpoint.jumphost,
                    endpoint.address,
                    target.verify_port,
                    target.verify_server_name,
                )
            else:
                der = self._fetch(endpoint.address, target.verify_port, target.verify_server_name)
        except ConnectionRefusedError:
            return False
        return der_sha256(der) == expected_sha256

    def resolve_tailscale_auth(self, ref: str) -> str:
        """Return the secret a ``tailscale:`` auth reference points at.

        Args:
            ref: Dotted secret path or ``secret://`` URI from the host's ``tailscale.auth``
                block.

        Raises:
            ValueError: If the reference does not resolve. The message holds the
                reference and a value-free reason, never a secret value.
        """
        env_config = self._load_environment_config()
        if env_config is None:
            raise ValueError(f"Tailscale auth secret '{ref}' does not resolve in the env secrets")
        try:
            with SecretRefLookup(env_config) as lookup:
                value = lookup.lookup(ref)
        except KeyError as exc:
            raise ValueError(
                f"Tailscale auth secret '{ref}' does not resolve in the env secrets"
                + (f": {exc.args[0]}" if is_secret_uri(ref) else "")
            ) from None
        if not value:
            raise ValueError(f"Tailscale auth secret '{ref}' does not resolve in the env secrets")
        return str(value)
