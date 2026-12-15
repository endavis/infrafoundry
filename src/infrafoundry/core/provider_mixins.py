"""Mixins providing common functionality for infrastructure providers.

These mixins extract repeated patterns from provider implementations,
reducing code duplication and standardizing provider behavior.
"""

import copy
import json
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, cast

import yaml
from jinja2 import Environment, FileSystemLoader, Template, TemplateNotFound

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.credential_override import resolve_settings
from infrafoundry.core.exceptions import TemplateError
from infrafoundry.core.package_secret_refs import (
    is_package_ref,
    package_ref_key,
    package_secret_var_name,
    package_var_slug,
    resolve_package_secret,
)
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_instances import split_provider_id
from infrafoundry.core.security.file_utils import secure_write
from infrafoundry.core.ssh_options import STRICT_HOST_KEY_OPTS
from infrafoundry.secrets.resolver import is_secret_uri, parse_secret_uri

#: Reserved prefix of a ``terraform_secrets`` entry that names another provider's Terraform
#: output instead of a SOPS key (#1536).
OUTPUT_REF_PREFIX = "outputs."


def is_output_ref(ref: str) -> bool:
    """Return True if a ``terraform_secrets`` entry is an ``outputs.*`` reference."""
    return ref.startswith(OUTPUT_REF_PREFIX)


_RESOURCE_DECL_RE = re.compile(r'^resource\s+"([^"]+)"\s+"([^"]+)"')

#: Pattern matching legal Terraform variable name characters.
_TF_VAR_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*$")


def sanitize_secret_ref_to_tf_var(dotted_path: str) -> str:
    """Convert a dotted secret path to a Terraform-safe variable name.

    Sanitization is deterministic and reversible-by-convention:
    - lowercase the path
    - replace ``.`` with ``_``

    The original dotted path is recoverable for error messages, since the
    framework knows the source key (it iterates ``terraform_secrets`` lists
    explicitly). The result is validated to match the Terraform variable
    name grammar (``^[a-zA-Z][a-zA-Z0-9_]*$``).

    Args:
        dotted_path: A dotted secret reference, e.g.
            ``"tailscale.oauth_client_secret"``.

    Returns:
        A Terraform-safe variable name (the ``TF_VAR_`` prefix is added by
        callers, not this function).

    Raises:
        ValueError: If the resulting name is not a legal Terraform variable
            identifier.
    """
    sanitized = dotted_path.lower().replace(".", "_")
    if not _TF_VAR_NAME_RE.match(sanitized):
        raise ValueError(
            f"Secret reference '{dotted_path}' sanitizes to '{sanitized}', "
            f"which is not a valid Terraform variable name "
            f"(must match ^[a-zA-Z][a-zA-Z0-9_]*$)."
        )
    return sanitized


def secret_uri_tf_var(uri: str) -> str:
    """Return the Terraform variable name for a ``secret://<backend>/<key>`` reference.

    The name is ``secret_<backend>_<slug(key)>``; the slug lowercases the key and turns every
    run of non-alphanumeric characters into ``_``.

    Args:
        uri: The ``secret://`` URI.

    Returns:
        A Terraform-safe variable name (without the ``TF_VAR_`` prefix).

    Raises:
        ValueError: If the URI is malformed or the name is not a legal Terraform identifier.
    """
    try:
        backend, key = parse_secret_uri(uri)
    except Exception as exc:
        raise ValueError(
            f"Secret reference '{uri}' is not a valid secret://<backend>/<key> URI"
        ) from exc
    name = f"secret_{package_var_slug(backend)}_{package_var_slug(key)}"
    if not _TF_VAR_NAME_RE.match(name) or name.endswith("_"):
        raise ValueError(
            f"Secret reference '{uri}' sanitizes to '{name}', "
            f"which is not a valid Terraform variable name"
        )
    return name


def secret_ref_tf_var(ref: str, resource: ResourceConfig | None = None) -> str:
    """Return the Terraform variable name for a secret reference on a resource.

    Unprefixed and ``outputs.`` refs keep the name ``sanitize_secret_ref_to_tf_var`` gives.
    A ``secret://<backend>/<key>`` URI is named ``secret_<backend>_<slug(key)>``.
    A ``package.<key>`` ref is named after the owning package so two packages that use the
    same key get distinct variables: ``package_<slug(package_path)>_<key>``.

    Args:
        ref: The secret reference.
        resource: The resource carrying the reference. Required for ``package.`` refs.

    Returns:
        A Terraform-safe variable name (without the ``TF_VAR_`` prefix).

    Raises:
        ValueError: If a ``package.`` ref has no resource from a package, or the name is
            not a legal Terraform variable identifier.
    """
    if is_secret_uri(ref):
        return secret_uri_tf_var(ref)
    if not is_package_ref(ref):
        return sanitize_secret_ref_to_tf_var(ref)
    if resource is None or resource.package_path is None:
        raise ValueError(
            f"Secret reference '{ref}' needs a resource from a package to name its variable"
        )
    name = package_secret_var_name(resource.package_path, package_ref_key(ref))
    if not _TF_VAR_NAME_RE.match(name):
        raise ValueError(
            f"Secret reference '{ref}' on resource '{resource.name}' sanitizes to '{name}', "
            f"which is not a valid Terraform variable name"
        )
    return name


def collect_terraform_secret_vars(resources: list[ResourceConfig]) -> list[dict[str, str]]:
    """Return the unique Terraform secret variables the resources declare.

    Walks each resource's ``terraform_secrets`` and names every ref with
    ``secret_ref_tf_var``. Entries are ``{"name": ..., "source": ...}`` in first-seen
    order, de-duplicated by name.

    Args:
        resources: Resource configs to scan.

    Returns:
        Ordered list of variable declarations for the ``variables.tf`` template.

    Raises:
        ValueError: If two different sources produce the same variable name.
        TypeError: If a ``terraform_secrets`` value is malformed.
    """
    seen: dict[str, tuple[str | None, str]] = {}
    result: list[dict[str, str]] = []
    for resource in resources:
        for ref in TerraformGeneratorMixin.collect_terraform_secret_refs([resource]):
            name = secret_ref_tf_var(ref, resource)
            package_path = resource.package_path if is_package_ref(ref) else None
            identity = (package_path, ref)
            if name in seen:
                if seen[name] != identity:
                    raise ValueError(
                        f"Secret references {seen[name][1]!r} (package {seen[name][0]!r}) and "
                        f"{ref!r} (package {package_path!r}) both map to Terraform variable "
                        f"'{name}'"
                    )
                continue
            seen[name] = identity
            source = f"{ref} ({package_path})" if package_path else ref
            result.append({"name": name, "source": source})
    return result


if TYPE_CHECKING:
    # Type stubs for mixin expectations - not used at runtime
    class _TerraformGeneratorBase(Protocol):
        """Protocol defining attributes expected by TerraformGeneratorMixin."""

        config_dir: Path
        terraform_dir: Path

        def _write_terraform_file(self, filename: str, content: str) -> None: ...

    class _TerraformProviderProtocol(_TerraformGeneratorBase, Protocol):
        """Protocol capturing provider attributes used by TerraformGeneratorMixin helpers."""

        name: str

        def ensure_directories(self) -> None: ...

        def group_resources_by_type(
            self, resources: list[ResourceConfig]
        ) -> dict[str, list[ResourceConfig]]: ...

        def render_template(self, template_name: str, **context: Any) -> str: ...
else:
    _TerraformGeneratorBase = object  # pragma: no cover - runtime stub
    _TerraformProviderProtocol = object  # pragma: no cover - runtime stub


class TemplateRendererMixin:
    """Mixin for providers that use Jinja2 template rendering.

    Provides:
    - Standard Jinja2 environment setup
    - Template loading and caching
    - Common template filters
    - Error handling for template rendering

    Usage:
        class MyProvider(ProviderBase, TemplateRendererMixin):
            def __init__(self, config_dir: Path, output_dir: Path):
                super().__init__("myprovider", config_dir, output_dir)
                self._setup_template_environment()

            def generate_terraform(self, resources):
                template = self.get_template("myprovider/main.tf.j2")
                content = template.render(resources=resources)
                self._write_terraform_file("main.tf", content)
    """

    if TYPE_CHECKING:
        # Provided by ProviderBase.
        name: str
        terraform_dir: Path
        ansible_dir: Path
        pyinfra_dir: Path

    def _setup_template_environment(
        self,
        template_subdir: str | None = None,
        **env_kwargs: Any,
    ) -> None:
        """Set up Jinja2 template environment.

        Args:
            template_subdir: Subdirectory within provider for templates (default: "templates")
            **env_kwargs: Additional kwargs to pass to Jinja2 Environment
        """
        if not hasattr(self, "name"):
            raise AttributeError(
                "TemplateRendererMixin requires 'name' attribute (from ProviderBase)"
            )

        # Determine template directory
        provider_dir = Path(__file__).parent.parent / "providers" / split_provider_id(self.name)[0]
        if template_subdir:
            self.template_dir = provider_dir / template_subdir
        else:
            self.template_dir = provider_dir / "templates"

        # Set up Jinja2 environment with defaults
        # Pass parameters explicitly for proper type checking
        # env_kwargs can override defaults or provide additional parameters
        extensions = env_kwargs.pop("extensions", [])
        if "jinja2.ext.do" not in extensions:
            extensions.append("jinja2.ext.do")

        # autoescape=False is intentional - we're generating Terraform/Ansible code,
        # not HTML. HTML escaping would break infrastructure configuration syntax.
        self.jinja_env = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            trim_blocks=env_kwargs.pop("trim_blocks", True),
            lstrip_blocks=env_kwargs.pop("lstrip_blocks", True),
            keep_trailing_newline=env_kwargs.pop("keep_trailing_newline", True),
            extensions=extensions,
            autoescape=False,  # nosec B701  # infrastructure code, not HTML
            **env_kwargs,  # Pass through any additional parameters
        )

        # Register common filters
        self._register_common_filters()

        # Set up logger if not already present
        if not hasattr(self, "_logger"):
            self._logger = logging.getLogger(f"{self.__class__.__name__}")

    def _register_common_filters(self) -> None:
        """Register common Jinja2 filters used across providers."""
        # Strict host-key option for generated ssh/rsync commands (#1588)
        self.jinja_env.globals["ssh_host_key_opts"] = STRICT_HOST_KEY_OPTS

        # Convert hyphens to underscores (for Terraform resource names)
        self.jinja_env.filters["to_terraform_name"] = lambda s: str(s).replace("-", "_")

        # Convert to snake_case
        self.jinja_env.filters["to_snake_case"] = lambda s: (
            str(s).lower().replace("-", "_").replace(" ", "_")
        )

        # Convert to kebab-case
        self.jinja_env.filters["to_kebab_case"] = lambda s: (
            str(s).lower().replace("_", "-").replace(" ", "-")
        )

        # Quote string for YAML/JSON
        self.jinja_env.filters["quote"] = lambda s: f'"{s}"'

        # Python repr for code generation
        self.jinja_env.filters["repr"] = repr

        # Generate deterministic MAC addresses from strings
        from infrafoundry.core.config.filters import generate_mac

        self.jinja_env.filters["generate_mac"] = generate_mac

    def get_template(self, template_name: str) -> Template:
        """Load a Jinja2 template by name.

        Args:
            template_name: Template file name (relative to template_dir)

        Returns:
            Loaded Jinja2 template

        Raises:
            TemplateError: If template cannot be loaded
        """
        try:
            return self.jinja_env.get_template(template_name)
        except TemplateNotFound as e:
            if hasattr(self, "_logger"):
                self._logger.error(f"Template not found: {template_name}")
            raise TemplateError(
                f"Template not found: {template_name}",
                context={"template": template_name},
            ) from e
        except Exception as e:
            if hasattr(self, "_logger"):
                self._logger.error(f"Failed to load template {template_name}: {e}")
            raise TemplateError(
                f"Failed to load template: {e}",
                context={"template": template_name},
            ) from e

    def render_template(
        self,
        template_name: str,
        context: dict[str, Any],
    ) -> str:
        """Render a template with given context.

        Args:
            template_name: Template file name
            context: Template variables

        Returns:
            Rendered template content

        Raises:
            TemplateError: If template rendering fails
        """
        template = self.get_template(template_name)
        try:
            return template.render(**context)
        except Exception as e:
            if hasattr(self, "_logger"):
                self._logger.error(f"Failed to render template {template_name}: {e}")
            raise TemplateError(
                f"Failed to render template: {e}",
                context={"template": template_name},
            ) from e

    def _write_terraform_file(self, filename: str, content: str) -> None:
        """Write content to a Terraform file.

        Args:
            filename: Name of the .tf file
            content: File content
        """
        if not hasattr(self, "terraform_dir"):
            raise AttributeError("Missing terraform_dir attribute (from ProviderBase)")

        file_path = Path(self.terraform_dir) / filename
        file_path.write_text(content)

        if hasattr(self, "_logger"):
            self._logger.debug(f"Wrote Terraform file: {file_path}")

    def _write_ansible_file(self, filename: str, content: str) -> None:
        """Write content to an Ansible file.

        Args:
            filename: Name of the file
            content: File content
        """
        if not hasattr(self, "ansible_dir"):
            raise AttributeError("Missing ansible_dir attribute (from ProviderBase)")

        file_path = Path(self.ansible_dir) / filename
        file_path.write_text(content)

        if hasattr(self, "_logger"):
            self._logger.debug(f"Wrote Ansible file: {file_path}")

    def _write_pyinfra_file(self, filename: str, content: str) -> None:
        """Write content to a pyinfra file.

        Args:
            filename: Name of the file
            content: File content
        """
        if not hasattr(self, "pyinfra_dir"):
            raise AttributeError("Missing pyinfra_dir attribute (from ProviderBase)")

        file_path = Path(self.pyinfra_dir) / filename
        file_path.write_text(content)

        if hasattr(self, "_logger"):
            self._logger.debug(f"Wrote pyinfra file: {file_path}")


class ResourceGrouperMixin:
    """Mixin for grouping resources by type.

    Provides:
    - Resource grouping by type
    - Resource type validation
    - Consistent resource organization

    Usage:
        class MyProvider(ProviderBase, ResourceGrouperMixin):
            def generate_terraform(self, resources):
                grouped = self.group_resources_by_type(resources)

                if "vm" in grouped:
                    self._generate_vms(grouped["vm"])

                if "network" in grouped:
                    self._generate_networks(grouped["network"])
    """

    if TYPE_CHECKING:
        # Provided by ProviderBase and TemplateRendererMixin.
        _logger: logging.Logger

        def get_resource_types(self) -> list[str]: ...

    def group_resources_by_type(
        self,
        resources: list[ResourceConfig],
    ) -> dict[str, list[ResourceConfig]]:
        """Group resources by their type field.

        Args:
            resources: List of resources to group

        Returns:
            Dictionary mapping resource types to lists of resources

        Example:
            >>> resources = [
            ...     ResourceConfig(name="vm1", type="vm", ...),
            ...     ResourceConfig(name="vm2", type="vm", ...),
            ...     ResourceConfig(name="net1", type="network", ...),
            ... ]
            >>> grouped = self.group_resources_by_type(resources)
            >>> grouped.keys()
            dict_keys(['vm', 'network'])
            >>> len(grouped['vm'])
            2
        """
        resources_by_type: dict[str, list[ResourceConfig]] = defaultdict(list)

        for resource in resources:
            resources_by_type[resource.type].append(resource)

        # Log grouping summary
        if hasattr(self, "_logger") and resources:
            summary = {rtype: len(rlist) for rtype, rlist in resources_by_type.items()}
            self._logger.debug(f"Grouped resources by type: {summary}")

        return dict(resources_by_type)

    def validate_resource_types(
        self,
        resources: list[ResourceConfig],
        supported_types: list[str] | None = None,
    ) -> tuple[list[ResourceConfig], list[ResourceConfig]]:
        """Validate that resources have supported types.

        Args:
            resources: Resources to validate
            supported_types: List of supported type names (if None, uses get_resource_types())

        Returns:
            Tuple of (valid_resources, invalid_resources)
        """
        if supported_types is None:
            if hasattr(self, "get_resource_types"):
                supported_types = self.get_resource_types()
            else:
                # No validation if no supported types defined
                return resources, []

        valid = []
        invalid = []

        for resource in resources:
            if resource.type in supported_types:
                valid.append(resource)
            else:
                invalid.append(resource)
                if hasattr(self, "_logger"):
                    self._logger.warning(
                        f"Unsupported resource type: {resource.type} for resource {resource.name}"
                    )

        return valid, invalid

    def get_resource_names_by_type(
        self,
        resources: list[ResourceConfig],
        resource_type: str,
    ) -> set[str]:
        """Get all resource names of a specific type.

        Useful for validation (checking if referenced resources exist).

        Args:
            resources: List of resources
            resource_type: Type to filter by

        Returns:
            Set of resource names with the given type
        """
        return {r.name for r in resources if r.type == resource_type}

    def count_resources_by_type(self, resources: list[ResourceConfig]) -> dict[str, int]:
        """Count resources by type.

        Args:
            resources: List of resources

        Returns:
            Dictionary mapping types to counts
        """
        counts: dict[str, int] = defaultdict(int)
        for resource in resources:
            counts[resource.type] += 1
        return dict(counts)


class TerraformGeneratorMixin:
    """Mixin providing helpers for generating terraform.tfvars files.

    This mixin expects the following attributes from the mixed-in class:
    - config_dir: Path to configuration directory
    - terraform_dir: Path to terraform output directory
    - _write_terraform_file(filename, content): Method to write terraform files
    """

    _TFVARS_HEADER = "# Configuration from settings.yaml\n"

    #: False for a provider that never calls ``render_backend`` (it is not a state peer).
    renders_terraform_backend: ClassVar[bool] = True

    #: Providers of the environment that render a backend; injected by the orchestrator.
    backend_peer_ids: frozenset[str] = frozenset()

    if TYPE_CHECKING:
        # Declare expected attributes for type checking
        config_dir: Path
        terraform_dir: Path
        _logger: logging.Logger

        def _write_terraform_file(self, filename: str, content: str) -> None: ...

        def render_template(self, template_name: str, context: dict[str, Any]) -> str: ...

    def _load_environment_config(self) -> EnvironmentConfig | None:
        """Load current environment configuration if available."""
        env_name = getattr(self, "_current_environment", None)
        if not env_name:
            return None

        # config_dir may be the envs/ directory (CLI) or envs/{env} (tests)
        # Try config_dir first, fall back to config_dir.parent
        settings_path = self.config_dir / env_name / "settings.yaml"
        if settings_path.exists():
            config_manager = ConfigManager(self.config_dir)
        else:
            config_manager = ConfigManager(self.config_dir.parent)
        try:
            return config_manager.load_environment(env_name)
        except FileNotFoundError:
            return None

    def _format_tfvar_line(self, name: str, value: Any) -> str:
        """Format a tfvar assignment."""
        return f"{name} = {json.dumps(value)}\n"

    def _append_tfvars_from_mapping(
        self,
        lines: list[str],
        provider_settings: dict[str, Any] | None,
        mapping: dict[str, str],
    ) -> None:
        """Append tfvar lines based on a settings-to-tfvar mapping."""
        if not provider_settings:
            return

        for source_key, tfvar_name in mapping.items():
            value = provider_settings.get(source_key)
            if value not in (None, ""):
                lines.append(self._format_tfvar_line(tfvar_name, value))

    def _append_ssh_tfvars(
        self,
        lines: list[str],
        env_config: EnvironmentConfig,
        provider_name: str,
        prefix: str,
    ) -> None:
        """Append SSH-specific tfvar lines if configured."""
        ssh_config = env_config.get_ssh_config(provider_name)
        if not ssh_config:
            return

        if getattr(ssh_config, "user", None):
            lines.append(self._format_tfvar_line(f"{prefix}_ssh_user", ssh_config.user))

        if getattr(ssh_config, "key_path", None):
            lines.append(
                self._format_tfvar_line(f"{prefix}_ssh_key_path", str(ssh_config.key_path))
            )

        if getattr(ssh_config, "port", None) and ssh_config.port != 22:
            lines.append(self._format_tfvar_line(f"{prefix}_ssh_port", ssh_config.port))

    def _write_tfvars_lines(self, lines: list[str]) -> None:
        """Write tfvars lines to terraform.tfvars."""
        if len(lines) <= 1:
            return

        tfvars_path = Path(self.terraform_dir) / "terraform.tfvars"
        secure_write(tfvars_path, "".join(lines))

    def generate_provider_tfvars(
        self,
        provider_name: str,
        mapping: dict[str, str],
        *,
        include_ssh: bool = False,
        ssh_prefix: str | None = None,
    ) -> None:
        """Generate tfvars content using provided mappings.

        .. deprecated::
            This method writes secrets to disk. Use
            :meth:`build_terraform_env_vars` instead, which returns
            ``TF_VAR_*`` environment variables for the runner. It deliberately does
            not resolve ``secret://`` URIs: that would write secrets into the file.
        """
        env_config = self._load_environment_config()
        if not env_config:
            return

        lines = [self._TFVARS_HEADER]
        provider_settings = env_config.get_provider_settings(provider_name)
        self._append_tfvars_from_mapping(lines, provider_settings, mapping)

        if include_ssh:
            self._append_ssh_tfvars(
                lines,
                env_config,
                provider_name,
                prefix=ssh_prefix or provider_name,
            )

        self._write_tfvars_lines(lines)

    def build_terraform_env_vars(
        self,
        provider_name: str,
        mapping: dict[str, str],
        *,
        include_ssh: bool = False,
        ssh_prefix: str | None = None,
        resources: list[ResourceConfig] | None = None,
    ) -> dict[str, str]:
        """Build TF_VAR_* env vars from provider settings (and resource secrets).

        This is the environment-variable counterpart of
        ``generate_provider_tfvars``. Instead of writing a file, it
        returns a dict suitable for merging into the subprocess
        environment.

        If ``resources`` is supplied, the method also walks each resource's
        optional ``terraform_secrets:`` list (a list of dotted paths into
        ``env_config.secrets``), resolves each path against the flattened
        secrets dict, and emits a ``TF_VAR_<sanitized>`` entry per unique
        reference. Unknown references raise ``KeyError`` with the offending
        path so misconfiguration is caught early. Sensitive values are
        never logged.

        Only the keys in ``mapping`` are resolved: ``secret://`` URIs in the provider
        settings (sops or bitwarden) resolve after any gated env-var override, and
        an unmapped URI never starts a vault client.

        Args:
            provider_name: Provider name used to look up settings
            mapping: Maps settings.yaml keys to terraform variable names
            include_ssh: Whether to include SSH settings
            ssh_prefix: Prefix for SSH variable names
            resources: Optional resource list. When provided, each
                resource's ``terraform_secrets`` field is resolved against
                the env's decrypted secrets and emitted as TF vars.

        Returns:
            Dict mapping ``TF_VAR_<name>`` to string values

        Raises:
            KeyError: If a resource references a secret path that does not
                exist in ``env_config.secrets``.
            SecretResolutionError: If a mapped settings URI cannot be resolved. The
                message names the URI, never a value.
        """
        env_config = self._load_environment_config()
        if not env_config:
            return {}

        result: dict[str, str] = {}
        provider_settings = self._terraform_provider_settings(env_config, provider_name)
        if provider_settings:
            # Gated <PROVIDER>_<KEY> env vars can redirect the apply (#783).
            if self._allows_settings_env_override(provider_name):
                provider_settings = resolve_settings(provider_name, provider_settings, mapping)
            selected = {k: provider_settings[k] for k in mapping if k in provider_settings}
            provider_settings = self._resolve_settings_secret_uris(env_config, selected)
            for source_key, tfvar_name in mapping.items():
                value = provider_settings.get(source_key)
                if value not in (None, ""):
                    result[f"TF_VAR_{tfvar_name}"] = (
                        json.dumps(value) if not isinstance(value, str) else value
                    )

        if include_ssh:
            ssh_config = env_config.get_ssh_config(provider_name)
            if ssh_config:
                prefix = ssh_prefix or provider_name
                if getattr(ssh_config, "user", None):
                    result[f"TF_VAR_{prefix}_ssh_user"] = str(ssh_config.user)
                if getattr(ssh_config, "key_path", None):
                    result[f"TF_VAR_{prefix}_ssh_key_path"] = str(ssh_config.key_path)
                if getattr(ssh_config, "port", None) and ssh_config.port != 22:
                    result[f"TF_VAR_{prefix}_ssh_port"] = str(ssh_config.port)

        # Resource-level terraform_secrets bridge.
        if resources:
            secret_vars = self._build_terraform_secret_env_vars(env_config, resources)
            result.update(secret_vars)

        return result

    @staticmethod
    def _resolve_settings_secret_uris(
        env_config: EnvironmentConfig, provider_settings: dict[str, Any]
    ) -> dict[str, Any]:
        """Resolve ``secret://sops/...`` URIs in provider settings.

        Args:
            env_config: Environment configuration carrying the decrypted secrets.
            provider_settings: Provider settings that may contain secret URIs.

        Returns:
            A new settings dict with the URIs replaced by their values.

        Raises:
            SecretResolutionError: If a URI cannot be resolved.
        """
        # Local import to avoid a circular import at module load time.
        from infrafoundry.secrets.environment import resolve_secret_settings

        return resolve_secret_settings(env_config, provider_settings) or {}

    @staticmethod
    def collect_terraform_secret_refs(
        resources: list[ResourceConfig],
    ) -> list[str]:
        """Return the unique, ordered list of ``terraform_secrets`` refs.

        Walks each resource's ``config["terraform_secrets"]`` list (if any)
        and returns the de-duplicated, insertion-ordered set of dotted
        secret paths. Used by both the env-var bridge and the variables.tf
        template context (so the same set of TF variables get declared).

        Args:
            resources: Resource configs to scan.

        Returns:
            Ordered, de-duplicated list of dotted secret paths.
        """
        seen: dict[str, None] = {}
        for resource in resources:
            refs = resource.config.get("terraform_secrets") if resource.config else None
            if not refs:
                continue
            if not isinstance(refs, list):
                raise TypeError(
                    f"Resource '{resource.name}' has a non-list "
                    f"terraform_secrets value: {type(refs).__name__}"
                )
            for ref in refs:
                if not isinstance(ref, str):
                    raise TypeError(
                        f"Resource '{resource.name}' has a non-string entry "
                        f"in terraform_secrets: {ref!r}"
                    )
                seen.setdefault(ref, None)
        return list(seen.keys())

    def _build_terraform_secret_env_vars(
        self,
        env_config: EnvironmentConfig,
        resources: list[ResourceConfig],
    ) -> dict[str, str]:
        """Resolve resource ``terraform_secrets`` refs against env secrets or a vault.

        A ``secret://<backend>/<key>`` ref is resolved through the environment's configured
        backends (checked before ``outputs.`` and ``package.``); the vault is queried here, at
        apply time, and only when such a ref is present.

        Args:
            env_config: Environment configuration with populated secrets.
            resources: Resources whose ``terraform_secrets`` refs to resolve.

        Returns:
            Dict mapping ``TF_VAR_<sanitized>`` to the secret value.

        Raises:
            KeyError: If a referenced secret path is not present in
                ``env_config.secrets``, or a ``secret://`` URI does not resolve. The message
                names the ref (and the resource for a URI); the value is never included.
        """
        from infrafoundry.secrets.environment import SecretRefLookup

        result: dict[str, str] = {}
        with SecretRefLookup(env_config) as lookup:
            for resource in resources:
                for ref in self.collect_terraform_secret_refs([resource]):
                    if is_secret_uri(ref):
                        tf_name = secret_ref_tf_var(ref, resource)
                        try:
                            result[f"TF_VAR_{tf_name}"] = lookup.lookup(ref)
                        except KeyError as exc:
                            raise KeyError(
                                f"terraform_secrets reference '{ref}' on resource "
                                f"'{resource.name}' did not resolve: {exc.args[0]}"
                            ) from None
                        continue
                    if is_output_ref(ref):
                        # Resolved from the producer's Terraform outputs by the runner (#1536).
                        continue
                    if is_package_ref(ref):
                        value = resolve_package_secret(
                            resource, ref, lookup=lookup
                        )  # KeyError, no value
                        result[f"TF_VAR_{secret_ref_tf_var(ref, resource)}"] = value
                        continue
                    tf_name = secret_ref_tf_var(ref, resource)
                    result[f"TF_VAR_{tf_name}"] = lookup.lookup(ref)
        # Raises when two different sources map to the same TF variable name.
        collect_terraform_secret_vars(resources)
        return result

    def _generate_import_blocks(self, rendered: str, context: dict[str, Any]) -> str:
        """Generate Terraform import blocks for resources with import_id.

        Scans the template context for ResourceConfig objects that have an
        ``import_id`` set, matches them against ``resource`` declarations in
        the rendered Terraform output, and returns import blocks to prepend.

        Args:
            rendered: Already-rendered Terraform content.
            context: Template context containing ResourceConfig objects.

        Returns:
            A string of import blocks (possibly empty).
        """
        importable: dict[str, str] = {}
        for value in context.values():
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, ResourceConfig) and item.import_id:
                        importable[item.name.replace("-", "_")] = item.import_id

        if not importable:
            return ""

        blocks: list[str] = []
        for line in rendered.splitlines():
            match = _RESOURCE_DECL_RE.match(line.strip())
            if match:
                tf_type, tf_name = match.group(1), match.group(2)
                if tf_name in importable:
                    blocks.append(
                        f'import {{\n  to = {tf_type}.{tf_name}\n  id = "{importable[tf_name]}"\n}}'
                    )

        return "\n\n".join(blocks)

    def render_and_write_terraform(
        self,
        template_name: str,
        *,
        context: dict[str, Any] | None = None,
        output_name: str,
    ) -> None:
        """Render a Terraform template and write it to disk in one step.

        This helper eliminates the repetitive pattern of rendering a template and
        immediately writing it to a Terraform file. Providers that mix in both
        TemplateRendererMixin and TerraformGeneratorMixin can call this method to
        keep their generation logic concise.

        Args:
            template_name: Template to render, relative to the provider templates dir.
            context: Template context (defaults to empty dict).
            output_name: Terraform file name to write to within terraform_dir.
        """
        if not hasattr(self, "render_template"):
            raise AttributeError(
                "render_and_write_terraform requires TemplateRendererMixin-style render_template"
            )
        if not hasattr(self, "_write_terraform_file"):
            raise AttributeError(
                "render_and_write_terraform requires TemplateRendererMixin _write_terraform_file"
            )

        rendered = self.render_template(template_name, context or {})
        import_blocks = self._generate_import_blocks(rendered, context or {})
        if import_blocks:
            rendered = import_blocks + "\n\n" + rendered
        self._write_terraform_file(output_name, rendered)

    # Files and directories preserved during stale .tf cleanup
    _PRESERVED_TF_FILES: frozenset[str] = frozenset({"terraform.tfvars"})
    _PRESERVED_TF_DIRS: frozenset[str] = frozenset({".terraform"})
    _PRESERVED_TF_PATTERNS: frozenset[str] = frozenset({"terraform.tfstate"})

    def _clean_stale_tf_files(self) -> list[Path]:
        """Remove stale .tf files from the terraform directory before regenerating.

        Preserves terraform.tfvars, .terraform/ directory, and state files.

        Returns:
            List of paths that were removed.
        """
        terraform_dir = Path(self.terraform_dir)
        if not terraform_dir.exists():
            return []

        removed: list[Path] = []
        for tf_file in terraform_dir.glob("*.tf"):
            if tf_file.name in self._PRESERVED_TF_FILES:
                continue
            tf_file.unlink()
            removed.append(tf_file)

        if removed and hasattr(self, "_logger"):
            self._logger.debug("Cleaned %d stale .tf file(s) from %s", len(removed), terraform_dir)

        return removed

    def prepare_terraform_generation(
        self,
        resources: list[ResourceConfig],
    ) -> dict[str, list[ResourceConfig]]:
        """Ensure directories exist, clean stale files, and group resources.

        Removes previously generated ``.tf`` files before regenerating to prevent
        stale resources from persisting when config entries are removed. Files
        like ``terraform.tfvars``, the ``.terraform/`` directory, and state files
        are preserved.

        Args:
            resources: Resources to generate Terraform for.

        Returns:
            Resources grouped by type for downstream template rendering.

        Raises:
            AttributeError: If required provider helpers are missing.
        """
        if not hasattr(self, "ensure_directories"):
            raise AttributeError(
                "prepare_terraform_generation requires ProviderBase.ensure_directories"
            )

        provider = cast("_TerraformProviderProtocol", self)
        provider.ensure_directories()

        # Clean stale .tf files before regenerating
        self._clean_stale_tf_files()

        group_resources = getattr(provider, "group_resources_by_type", None)
        if not group_resources:
            raise AttributeError(
                "prepare_terraform_generation requires ResourceGrouperMixin.group_resources_by_type"
            )

        return cast(dict[str, list[ResourceConfig]], group_resources(resources))

    def _terraform_provider_settings(
        self, env_config: EnvironmentConfig, provider_name: str
    ) -> dict[str, Any] | None:
        """Return the settings that feed ``TF_VAR_*``; override for per-instance settings."""
        return env_config.get_provider_settings(provider_name)

    def _allows_settings_env_override(self, provider_name: str) -> bool:
        """Return whether gated env vars may override the settings (default: yes)."""
        return True

    def render_provider_and_variables(
        self,
        *,
        provider_template: str | None = None,
        variables_template: str | None = None,
        variables_context: dict[str, Any] | None = None,
        provider_context: dict[str, Any] | None = None,
    ) -> None:
        """Render provider.tf and variables.tf using common defaults.

        Args:
            provider_template: Template name for provider configuration. Defaults to
                ``<provider type>/provider.tf.j2`` when omitted (the ``@<name>``
                instance suffix is dropped).
            variables_template: Template name for variables. Defaults to
                ``<provider type>/variables.tf.j2`` when omitted.
            variables_context: Context passed to the variables template.
            provider_context: Context passed to the provider template.
        """
        provider = cast("_TerraformProviderProtocol", self)

        self.render_and_write_terraform(
            provider_template or f"{split_provider_id(provider.name)[0]}/provider.tf.j2",
            context=provider_context or {},
            output_name="provider.tf",
        )

        provider_type = split_provider_id(provider.name)[0]
        variables_template_name = variables_template or f"{provider_type}/variables.tf.j2"
        self.render_and_write_terraform(
            variables_template_name,
            context=variables_context or {},
            output_name="variables.tf",
        )

    def render_outputs_terraform(
        self,
        resources_by_type: dict[str, list[ResourceConfig]],
        *,
        template_name: str | None = None,
    ) -> None:
        """Render outputs.tf using grouped resources.

        Args:
            resources_by_type: Resources grouped by type for templating.
            template_name: Optional template override. Defaults to
                ``<provider type>/outputs.tf.j2``.
        """
        provider = cast("_TerraformProviderProtocol", self)
        self.render_and_write_terraform(
            template_name or f"{split_provider_id(provider.name)[0]}/outputs.tf.j2",
            context={"resources_by_type": resources_by_type},
            output_name="outputs.tf",
        )

    def render_backend(self) -> bool:
        """Render backend.tf from environment backend configuration.

        Loads the backend configuration from the current environment's settings.yaml
        and generates a backend.tf file if a remote backend is configured.

        Returns:
            True if backend was rendered, False if no backend config or using local default

        Example:
            >>> provider.set_environment("prod")
            >>> provider.render_backend()  # Generates backend.tf if backend is configured
        """
        # Load environment configuration
        env_config = self._load_environment_config()
        if not env_config:
            return False

        # Check if backend is configured
        backend_config = env_config.backend
        if not backend_config:
            return False

        # Skip rendering for local backend (default)
        if backend_config.type.value == "local":
            return False

        # Validate backend configuration
        is_valid, error = backend_config.validate_backend()
        if not is_valid:
            raise ValueError(f"Invalid backend configuration: {error}")

        if backend_config.type.value == "s3" and not backend_config.supports_locking():
            getattr(self, "_logger", logging.getLogger(__name__)).warning(
                "S3 backend has no state locking; set `use_lockfile: true` "
                "(Terraform 1.10+) or `dynamodb_table`"
            )

        # Per-provider state location (#1464)
        from infrafoundry.core.backend_keys import resolve_backend_location

        provider_id = str(getattr(self, "name", ""))
        backend_dict = resolve_backend_location(
            backend_config, provider_id, self.backend_peer_ids
        ).config

        # Render backend.tf using common template
        # Template is in src/infrafoundry/templates/common/backend.tf.j2
        # We need to use render_template directly since the template is in a common location
        if hasattr(self, "render_template") and hasattr(self, "_write_terraform_file"):
            from pathlib import Path

            from jinja2 import Environment, FileSystemLoader

            # Load from common templates directory
            # autoescape=False is intentional - generating Terraform code, not HTML
            common_templates_dir = Path(__file__).parent.parent / "templates" / "common"
            env = Environment(
                loader=FileSystemLoader(str(common_templates_dir)),
                trim_blocks=True,
                lstrip_blocks=True,
                keep_trailing_newline=True,
                autoescape=False,  # nosec B701  # infrastructure code, not HTML
            )

            template = env.get_template("backend.tf.j2")
            content = template.render(
                backend_type=backend_config.type.value,
                backend_config=backend_dict,
                supports_locking=backend_config.supports_locking(),
            )

            self._write_terraform_file("backend.tf", content)
            return True

        return False


class CloudInitMixin:
    """Mixin for providers that process cloud-init snippets.

    Provides:
    - Loading cloud-init snippet YAML files from config directory
    - Variable substitution in snippets
    - Deep merging of multiple snippets
    - An inline ``cloud_init_extra`` mapping, deep-merged after the snippets

    Expects from the mixed-in class:
    - ``config_dir``: Path to configuration directory
    - ``_current_environment``: Current environment name (str or None)
    - ``fail_on_missing_snippets``: Whether to raise on missing snippets (bool)
    - ``_logger``: Logger instance

    Usage:
        class MyProvider(ProviderBase, CloudInitMixin):
            def _process_cloud_init_snippets(self, resource):
                resource_copy = copy.deepcopy(resource)
                merged = self._merge_cloud_init_snippets(resource_copy.config)
                if merged:
                    resource_copy.config["cloud_init_data"] = merged
                return resource_copy
    """

    if TYPE_CHECKING:
        config_dir: Path
        _current_environment: str | None
        fail_on_missing_snippets: bool
        _logger: logging.Logger

    def _merge_cloud_init_snippets(self, config: dict[str, Any]) -> dict[Any, Any] | None:
        """Load, substitute, and merge cloud-init snippets from config.

        Reads the ``cloud_init_snippets`` list from *config*, loads each
        snippet YAML file, applies variable substitution from
        ``cloud_init_vars``, and deep-merges all snippets together. A non-empty
        ``cloud_init_extra`` mapping (inline cloud-config, for example from a
        blueprint) is deep-merged after the snippets, so its lists are
        concatenated onto theirs. It needs no snippets and no variable
        substitution.

        Args:
            config: Resource configuration dict containing optional
                ``cloud_init_snippets``, ``cloud_init_vars`` and
                ``cloud_init_extra`` keys.

        Returns:
            Merged cloud-init dict, or None if no snippets were found and no
            extra is set.

        Raises:
            FileNotFoundError: If a snippet file is missing and
                ``self.fail_on_missing_snippets`` is True.
        """
        extra = config.get("cloud_init_extra")
        merged_extra: dict[Any, Any] = copy.deepcopy(extra) if isinstance(extra, dict) else {}

        snippet_names = config.get("cloud_init_snippets", [])
        if "cloud_init_snippets" not in config or not snippet_names:
            return merged_extra or None

        cloud_init_vars = config.get("cloud_init_vars", {})
        merged_cloud_init: dict[Any, Any] = {}

        for snippet_name in snippet_names:
            snippet_path = self._resolve_snippet_path(snippet_name)

            if not snippet_path.exists():
                message = f"Cloud-init snippet not found: {snippet_path}"
                if self.fail_on_missing_snippets:
                    raise FileNotFoundError(message)
                self._logger.warning(message)
                continue

            with open(snippet_path, encoding="utf-8") as f:
                snippet_content = f.read()

            # Substitute variables
            for var_name, var_value in cloud_init_vars.items():
                snippet_content = snippet_content.replace(f"${{{var_name}}}", str(var_value))

            snippet_data = yaml.safe_load(snippet_content)

            if snippet_data:
                CloudInitMixin._deep_merge(merged_cloud_init, snippet_data)

        if merged_extra:
            CloudInitMixin._deep_merge(merged_cloud_init, merged_extra)

        return merged_cloud_init if merged_cloud_init else None

    def _resolve_snippet_path(self, snippet_name: str) -> Path:
        """Resolve the filesystem path for a cloud-init snippet.

        Args:
            snippet_name: Snippet name (may contain subdirectories,
                e.g. ``storage/nfs``).

        Returns:
            Absolute path to the snippet YAML file.
        """
        if self._current_environment:
            return (
                self.config_dir
                / self._current_environment
                / "files"
                / "cloud-init-snippets"
                / f"{snippet_name}.yaml"
            )
        return self.config_dir / "files" / "cloud-init-snippets" / f"{snippet_name}.yaml"

    @staticmethod
    def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> None:
        """Deep merge overlay dict into base dict (modifies base in-place).

        - Dicts are merged recursively.
        - Lists are concatenated.
        - Scalars are overwritten by the overlay value.

        Args:
            base: Base dictionary to merge into.
            overlay: Dictionary to merge from.
        """
        for key, value in overlay.items():
            if key in base:
                if isinstance(base[key], dict) and isinstance(value, dict):
                    CloudInitMixin._deep_merge(base[key], value)
                elif isinstance(base[key], list) and isinstance(value, list):
                    base[key].extend(value)
                else:
                    base[key] = value
            else:
                base[key] = value
