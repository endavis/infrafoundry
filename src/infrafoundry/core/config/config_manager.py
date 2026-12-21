"""Refactored configuration manager - coordinates between loaders."""

import copy
import hashlib
import hmac
import os
import threading
import warnings
from pathlib import Path
from typing import Any

import yaml

from infrafoundry.core.base_manager import PathBasedManager
from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.deprecated_settings import NOTIFICATIONS_DEPRECATION
from infrafoundry.core.config.host_key_scope import HostKeyScope, active_host_key_scope
from infrafoundry.core.config.models import EnvironmentConfig, IaCTool, PackageManifest
from infrafoundry.core.config.package_loader import PackageLoader
from infrafoundry.core.config.provider_centric_loader import ProviderCentricLoader
from infrafoundry.core.config.resource_centric_loader import ResourceCentricLoader
from infrafoundry.core.config.sops import load_yaml_with_sops
from infrafoundry.core.exceptions import (
    DuplicateResourceNameError,
    InvalidConfigurationError,
    PackageNotFoundError,
    ResourceFilterError,
)
from infrafoundry.core.generated_secrets import apply_generated_store, apply_host_key_store
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_instances import INSTANCE_SEPARATOR, normalize_instance_providers
from infrafoundry.core.secrets.provider import SecretProvider
from infrafoundry.core.secrets.secret_manager import (
    DEFAULT_SECRETS_FILENAME,
    SecretManager,
)

#: Environment variable prefixes that can change what a load decrypts or returns (SOPS and age
#: key locations, INFRAFOUNDRY_* switches). Their values are part of the shared-cache key.
_LOAD_ENV_PREFIXES = ("SOPS_", "AGE", "INFRAFOUNDRY_")

#: Environments loaded earlier in this process, shared by every ``ConfigManager`` built without a
#: custom secret provider. Held in memory only: nothing in it is written, logged or pickled.
_SHARED_ENV_CACHE: dict[tuple[Any, ...], tuple[tuple[Any, ...], EnvironmentConfig]] = {}
_SHARED_ENV_LOCK = threading.Lock()


def clear_shared_environment_cache() -> None:
    """Forget every environment shared between ``ConfigManager`` instances.

    Tests call this between cases; production code never needs to, because a shared entry is
    validated against the files it was read from on every use.
    """
    with _SHARED_ENV_LOCK:
        _SHARED_ENV_CACHE.clear()


def _dir_fingerprint(directory: Path) -> tuple[Any, ...]:
    """Identify the regular files in ``directory`` by name, inode, mtime and size.

    A file that is edited, replaced, added or removed changes the result, so a cached
    environment cannot outlive a change to settings, secrets, ``.sops.yaml`` or an age key
    file kept beside them.
    """
    try:
        with os.scandir(directory) as entries:
            return tuple(
                sorted(
                    (e.name, st.st_ino, st.st_mtime_ns, st.st_size)
                    for e in entries
                    if e.is_file() and (st := e.stat()) is not None
                )
            )
    except OSError:
        return ()


#: Directory names a configuration digest never descends into.
_DIGEST_SKIPPED_DIRS = frozenset({".git", "__pycache__"})
#: Dotfiles a configuration digest still reads: they change what a load decrypts.
_DIGEST_KEPT_DOTFILES = frozenset({".sops.yaml"})


def _digest_skips(name: str) -> bool:
    """Whether a file name is an editor swap, backup or lock file, or a hidden file."""
    if name in _DIGEST_KEPT_DOTFILES:
        return False
    return (
        name.startswith(".") or name.endswith("~") or (name.startswith("#") and name.endswith("#"))
    )


def _digest_files(root: Path, *, recursive: bool) -> list[Path]:
    """List the files a digest covers under *root*, sorted, never following a linked directory."""
    found: list[Path] = []
    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in _DIGEST_SKIPPED_DIRS)
        found.extend(Path(directory) / n for n in sorted(names) if not _digest_skips(n))
        if not recursive:
            break
    return found


class ConfigManager(PathBasedManager):
    """Manages configuration loading and validation.

    Coordinates between ProviderCentricLoader and ResourceCentricLoader
    to support both configuration formats.
    """

    def __init__(
        self,
        base_dir: Path | None = None,
        secret_provider: SecretProvider | None = None,
    ) -> None:
        """Initialize configuration manager.

        Args:
            base_dir: Base directory for configs
                (defaults to INFRAFOUNDRY_CONFIG_REPO/envs)
            secret_provider: Provider used to load package secrets.
                Forwarded to ``ProviderCentricLoader`` and ``PackageLoader``.

        Raises:
            ValueError: If base_dir is None and INFRAFOUNDRY_CONFIG_REPO is not set
        """
        # Initialize base manager with logging
        super().__init__()

        # Resolve base directory using PathBasedManager pattern
        if base_dir is None:
            config_repo = self._get_env_var("INFRAFOUNDRY_CONFIG_REPO")
            if not config_repo:
                raise ValueError(
                    "INFRAFOUNDRY_CONFIG_REPO environment variable must be set. "
                    "Please point it to your configuration repository. "
                    "See docs/configuration/separate-config-repo.md for setup instructions."
                )
            # Config repo is specified - use its envs subdirectory
            base_dir = Path(config_repo) / "envs"

        self.base_dir: Path = base_dir  # Type assertion - base_dir is always Path here
        self._log_debug(f"Initialized ConfigManager with base_dir: {self.base_dir}")

        # Stash the secret provider for use when populating env_config.secrets
        self._secret_provider = secret_provider

        # Initialize blueprint resolver and loaders
        self._blueprint_resolver = BlueprintResolver(base_dir)
        self.provider_centric = ProviderCentricLoader(
            base_dir, self._blueprint_resolver, secret_provider, self._overlay_host_keys
        )
        self.resource_centric = ResourceCentricLoader(base_dir)
        self._package_loader = PackageLoader(
            base_dir, self._blueprint_resolver, secret_provider, self._overlay_host_keys
        )

        # Per-instance memoization of the two expensive loads. The environment
        # key includes INFRAFOUNDRY_IAC_TOOL because that variable is read on
        # every load and changes the result. There is no mtime invalidation.
        self._env_cache: dict[tuple[str, str | None], EnvironmentConfig] = {}
        # Keyed by the active host-key scope too, so a load under a narrow scope is never
        # reused by a wider one (#1984).
        self._resources_cache: dict[
            tuple[str, HostKeyScope | None],
            tuple[list[ResourceConfig], dict[str, list[dict[str, Any]]]],
        ] = {}
        self._cache_counters: dict[str, int] = {
            "environment_hits": 0,
            "environment_misses": 0,
            "resources_hits": 0,
            "resources_misses": 0,
        }

    def clear_cache(self) -> None:
        """Empty the environment and resource caches.

        Also forgets the environments this process shares between managers, so the
        next load reads the files again. The hit and miss counters from
        ``cache_stats()`` are cumulative and are not reset.
        """
        clear_shared_environment_cache()
        self._env_cache.clear()
        self._resources_cache.clear()
        self._log_debug("Config cache cleared")

    def cache_stats(self) -> dict[str, int]:
        """Return cumulative cache hit and miss counts.

        Returns:
            A new dict with ``environment_hits``, ``environment_misses``,
            ``resources_hits`` and ``resources_misses``.
        """
        return dict(self._cache_counters)

    def load_environment(self, env_name: str) -> EnvironmentConfig:
        """Load environment configuration.

        Results are memoized per instance (keyed on the environment name and
        ``INFRAFOUNDRY_IAC_TOOL``) and returned as deep copies. Call
        ``clear_cache()`` to force a reload.

        Args:
            env_name: Environment name (e.g., 'dev', 'prod')

        Returns:
            EnvironmentConfig object

        Raises:
            FileNotFoundError: If environment config doesn't exist
        """
        cache_key = (env_name, os.getenv("INFRAFOUNDRY_IAC_TOOL"))
        cached = self._env_cache.get(cache_key)
        if cached is not None:
            self._cache_counters["environment_hits"] += 1
            self._log_debug(
                f"Config cache hit: load_environment({env_name}) "
                f"hits={self._cache_counters['environment_hits']} "
                f"misses={self._cache_counters['environment_misses']}"
            )
            return cached.model_copy(deep=True)
        self._cache_counters["environment_misses"] += 1
        self._log_debug(
            f"Config cache miss: load_environment({env_name}) "
            f"hits={self._cache_counters['environment_hits']} "
            f"misses={self._cache_counters['environment_misses']}"
        )

        shared_key = self._shared_cache_key(env_name)
        fingerprint = self._files_fingerprint(env_name) if shared_key is not None else ()
        if shared_key is not None:
            with _SHARED_ENV_LOCK:
                shared = _SHARED_ENV_CACHE.get(shared_key)
            if shared is not None and shared[0] == fingerprint:
                self._log_debug(f"Shared config cache hit: load_environment({env_name})")
                self._env_cache[cache_key] = shared[1]
                return shared[1].model_copy(deep=True)

        env_config = self._load_environment_uncached(env_name)
        self._env_cache[cache_key] = env_config
        if shared_key is not None:
            with _SHARED_ENV_LOCK:
                _SHARED_ENV_CACHE[shared_key] = (fingerprint, env_config)
        return env_config.model_copy(deep=True)

    def _shared_cache_key(self, env_name: str) -> tuple[Any, ...] | None:
        """Return the key of the process-wide cache entry for ``env_name``.

        The key holds the config dir, the environment and the relevant environment variables,
        so a result is never served to a caller whose settings differ. A manager with a custom
        secret provider decrypts differently and never shares (``None``).
        """
        if self._secret_provider is not None:
            return None
        env_vars = tuple(
            sorted(kv for kv in os.environ.items() if kv[0].startswith(_LOAD_ENV_PREFIXES))
        )
        return (str(self.base_dir.resolve()), env_name, env_vars)

    def _files_fingerprint(self, env_name: str) -> tuple[Any, ...]:
        """Identity of the files an environment load can read."""
        return (_dir_fingerprint(self.base_dir), _dir_fingerprint(self.base_dir / env_name))

    def _load_environment_uncached(self, env_name: str) -> EnvironmentConfig:
        """Read, parse and decrypt the environment from disk."""
        settings_file = self.base_dir / env_name / "settings.yaml"

        if not settings_file.exists():
            error_msg = f"Environment config not found: {settings_file}"
            self._log_error(error_msg)
            raise FileNotFoundError(error_msg)

        self._log_debug(f"Loading environment config: {env_name}")
        try:
            data = self._load_yaml_with_sops(settings_file)
        except yaml.YAMLError as e:
            error_msg = f"Invalid YAML in {settings_file}: {e}"
            self._log_error(error_msg)
            raise InvalidConfigurationError(error_msg) from e

        if not data:
            # Ensure we return an empty but valid EnvironmentConfig if file is empty
            data = {}

        # Environment variable override for IaC tool selection
        iac_tool_env = os.getenv("INFRAFOUNDRY_IAC_TOOL")
        if iac_tool_env:
            try:
                IaCTool(iac_tool_env)  # Validate the value
                data["iac_tool"] = iac_tool_env
            except ValueError:
                self._log_warning(f"Invalid INFRAFOUNDRY_IAC_TOOL value '{iac_tool_env}', ignoring")

        env_config = EnvironmentConfig(**data)

        # Populate decrypted secrets onto env_config (if a secrets file
        # exists for this env). This is what enables resource-level
        # ``terraform_secrets:`` references to resolve at apply time.
        self._populate_secrets(env_name, env_config)

        if env_config.notifications is not None:
            self._log_warning(f"{env_name}: {NOTIFICATIONS_DEPRECATION}")

        self._log_debug(f"Loaded environment config: {env_name}")
        return env_config

    def _populate_secrets(self, env_name: str, env_config: EnvironmentConfig) -> None:
        """Decrypt the env's secrets file (if any) and attach to env_config.

        Defensive wrapper around ``SecretManager.populate_environment_config``.
        Skipped silently if no secrets file is present. Errors during
        decryption propagate so callers see the failure.

        Args:
            env_name: Environment name.
            env_config: EnvironmentConfig to populate in place.
        """
        secrets_file = self.base_dir / env_name / DEFAULT_SECRETS_FILENAME
        if not secrets_file.exists():
            return

        secret_manager = SecretManager(
            env_name=env_name,
            secrets_dir=self.base_dir / env_name,
            provider=self._secret_provider,
        )
        secret_manager.populate_environment_config(env_config)

    @staticmethod
    def _load_yaml_with_sops(file_path: Path) -> dict[str, Any]:
        """Load a YAML file, decrypting with SOPS if encrypted.

        Delegates to the shared :func:`~infrafoundry.core.config.sops.load_yaml_with_sops`
        utility.

        Args:
            file_path: Path to the YAML file.

        Returns:
            Parsed YAML data as a dictionary.
        """
        return load_yaml_with_sops(file_path)

    def load_resources(
        self, env_name: str, provider: str, resource_file: str
    ) -> list[ResourceConfig]:
        """Load resource configurations for a provider from a specific file.

        Delegates to ProviderCentricLoader.

        Args:
            env_name: Environment name
            provider: Provider name (e.g., 'proxmox')
            resource_file: Resource filename without extension (e.g., 'vm', 'vm-01')

        Returns:
            List of ResourceConfig objects
        """
        return self.provider_centric.load_resources(env_name, provider, resource_file)

    def load_resource_centric_files(self, env_name: str) -> list[ResourceConfig]:
        """Load resource-centric configuration files.

        Delegates to ResourceCentricLoader.

        Args:
            env_name: Environment name

        Returns:
            List of ResourceConfig objects from all resource-centric files
        """
        return self.resource_centric.load_resources(env_name)

    def get_all_resources(self, env_name: str, provider: str) -> list[ResourceConfig]:
        """Load all resources for a provider in an environment.

        Supports both provider-centric and resource-centric formats:
        - Provider-centric: envs/{env}/{provider}/*.yaml
        - Resource-centric: envs/{env}/resources/*.yaml

        Args:
            env_name: Environment name
            provider: Provider name

        Returns:
            List of all ResourceConfig objects for the provider
        """
        all_resources = []

        # Load from provider-centric structure
        all_resources.extend(self.provider_centric.get_all_resources(env_name, provider))

        # Load from resource-centric structure
        all_resources.extend(self.resource_centric.get_resources_for_provider(env_name, provider))

        self._normalize_instances(env_name, all_resources)
        self._apply_generated_store(env_name, all_resources)
        return all_resources

    def _apply_generated_store(self, env_name: str, resources: list[ResourceConfig]) -> None:
        """Overlay generated secrets from the configured ``secret_store`` onto certificates.

        Returns at once unless a certificate resource exists, so an environment without one
        never reads its settings here and never contacts a vault (#1867).

        Args:
            env_name: Environment name.
            resources: Freshly loaded resources, changed in place.

        Raises:
            SecretError: If the configured backend cannot be read.
        """
        if not any(r.provider == "acme" and r.type == "certificate" for r in resources):
            return
        env_config = self.load_environment(env_name)
        apply_generated_store(env_config, env_name, resources)

    def _overlay_host_keys(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        package_secrets: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        """Merge host keys from the configured ``secret_store`` into a package's secrets.

        Called by the package loader before it derives anything from the secrets, so the
        known-hosts values carry the vault's keys (#1868). The loader calls it only for
        packages inside the active host-key scope (#1984).

        Raises:
            SecretError: If the configured backend cannot be read.
        """
        env_config = self.load_environment(env_name)
        return apply_host_key_store(env_config, env_name, resources, package_secrets)

    def _normalize_instances(self, env_name: str, resources: list[ResourceConfig]) -> None:
        """Rewrite instance-stamped resources onto their final provider ids (#1450).

        The environment settings are read only when a resource names a provider
        instance, so an environment without an instance map never pays for the lookup.

        Args:
            env_name: Environment name.
            resources: Freshly loaded resources, rewritten in place.

        Raises:
            InvalidConfigurationError: If a resource names an undeclared provider instance.
        """
        if not any(INSTANCE_SEPARATOR in r.provider for r in resources):
            return
        env_config = self.load_environment(env_name)
        normalize_instance_providers(resources, env_config.provider_settings)

    def get_all_resources_all_providers(self, env_name: str) -> list[ResourceConfig]:
        """Load all resources from all providers in an environment.

        Supports both provider-centric and resource-centric formats.
        Discovers providers dynamically from available resources.

        Results are memoized per instance and returned as deep copies. A cache
        hit replaces the provider-centric loader's pending package events with
        the events stored for that load. Call ``clear_cache()`` to force a reload.

        Args:
            env_name: Environment name

        Returns:
            List of all ResourceConfig objects from all providers

        Raises:
            DuplicateResourceNameError: If duplicate resource names are found; the
                message names each location with its resource type
        """
        cache_key = (env_name, active_host_key_scope())
        cached_entry = self._resources_cache.get(cache_key)
        if cached_entry is not None:
            cached_resources, cached_events = cached_entry
            self._cache_counters["resources_hits"] += 1
            self._log_debug(
                f"Config cache hit: get_all_resources_all_providers({env_name}) "
                f"hits={self._cache_counters['resources_hits']} "
                f"misses={self._cache_counters['resources_misses']}"
            )
            self.provider_centric._pending_package_events = copy.deepcopy(cached_events)
            return [r.model_copy(deep=True) for r in cached_resources]
        self._cache_counters["resources_misses"] += 1
        self._log_debug(
            f"Config cache miss: get_all_resources_all_providers({env_name}) "
            f"hits={self._cache_counters['resources_hits']} "
            f"misses={self._cache_counters['resources_misses']}"
        )

        all_resources = []
        resource_locations: dict[str, list[str]] = {}  # Track where each resource is defined
        loose_resource_files: list[str] = []  # Track loose resource files for deprecation

        # Discover and load from provider-centric directories
        discovered_providers = self.provider_centric.discover_providers(env_name)

        for provider_name in discovered_providers:
            provider_dir = self.base_dir / env_name / provider_name
            for config_file in provider_dir.glob("*.yaml"):
                if config_file.name == "settings.yaml":
                    continue

                resource_file = config_file.stem
                resources = self.provider_centric.load_resources(
                    env_name, provider_name, resource_file
                )
                self._normalize_instances(env_name, resources)

                # Track location for each resource
                for resource in resources:
                    key = f"{resource.provider}:{resource.name}"
                    if key not in resource_locations:
                        resource_locations[key] = []
                    resource_locations[key].append(f"{resource.type} ({config_file})")

                if resources:
                    loose_resource_files.append(str(config_file))

                all_resources.extend(resources)

        # Clear any stale package events from previous calls (e.g., from
        # build_dependency_graph) that did not drain the buffer.
        self.provider_centric._pending_package_events = {}

        # Load from infrastructure packages in provider subdirectories
        for provider_name in discovered_providers:
            for package_dir in self.provider_centric._package_loader.discover_packages(
                env_name, provider_name
            ):
                pkg_resources, pkg_events, pkg_vars = (
                    self.provider_centric._package_loader.load_package(
                        package_dir, provider_name, env_name
                    )
                )
                self._normalize_instances(env_name, pkg_resources)
                # Attach package variables to each resource
                for resource in pkg_resources:
                    if pkg_vars:
                        resource.package_variables = pkg_vars
                    key = f"{resource.provider}:{resource.name}"
                    if key not in resource_locations:
                        resource_locations[key] = []
                    resource_locations[key].append(
                        f"{resource.type} ({package_dir / 'infrafoundry.yml'})"
                    )

                all_resources.extend(pkg_resources)
                for event_type, handlers in pkg_events.items():
                    self.provider_centric._pending_package_events.setdefault(event_type, []).extend(
                        handlers
                    )

        # Load env-root packages (directories at envs/{env}/ with infrafoundry.yml)
        for package_dir in self._package_loader.discover_env_root_packages(env_name):
            manifest = self._package_loader._parse_manifest(
                package_dir / PackageLoader.MANIFEST_FILENAME
            )
            if not manifest.provider:
                raise InvalidConfigurationError(
                    f"Env-root package '{manifest.name}' at {package_dir} "
                    f"must declare a 'provider' field in its manifest. "
                    f"Provider cannot be inferred for packages outside provider directories."
                )
            pkg_resources, pkg_events, pkg_vars = self._package_loader.load_package(
                package_dir, manifest.provider, env_name
            )
            self._normalize_instances(env_name, pkg_resources)
            # Attach package variables to each resource
            for resource in pkg_resources:
                if pkg_vars:
                    resource.package_variables = pkg_vars
                key = f"{resource.provider}:{resource.name}"
                if key not in resource_locations:
                    resource_locations[key] = []
                resource_locations[key].append(
                    f"{resource.type} ({package_dir / 'infrafoundry.yml'})"
                )

            all_resources.extend(pkg_resources)
            for event_type, handlers in pkg_events.items():
                self.provider_centric._pending_package_events.setdefault(event_type, []).extend(
                    handlers
                )

        # Load from resource-centric files
        resources_dir = self.base_dir / env_name / "resources"
        if resources_dir.exists():
            for config_file in resources_dir.glob("*.yaml"):
                resources = self.resource_centric._load_single_file(config_file)
                self._normalize_instances(env_name, resources)

                # Track location for each resource
                for resource in resources:
                    key = f"{resource.provider}:{resource.name}"
                    if key not in resource_locations:
                        resource_locations[key] = []
                    resource_locations[key].append(f"{resource.type} ({config_file})")

                if resources:
                    loose_resource_files.append(str(config_file))

                all_resources.extend(resources)

        # Emit deprecation warnings for loose resources (not in packages)
        if loose_resource_files:
            file_list = ", ".join(loose_resource_files)
            warnings.warn(
                f"Loose resources (not in packages) are deprecated and will be "
                f"removed in a future release. Migrate these files to infrastructure "
                f"packages with an infrafoundry.yml manifest: {file_list}",
                DeprecationWarning,
                stacklevel=2,
            )

        # Check for duplicate resource names
        duplicates = [
            f"{key} found in: {', '.join(locations)}"
            for key, locations in resource_locations.items()
            if len(locations) > 1
        ]

        if duplicates:
            raise DuplicateResourceNameError(
                f"Duplicate resource names found in environment '{env_name}':\n  "
                + "\n  ".join(duplicates)
                + "\n\nEach resource name must be unique within its provider."
            )

        self._apply_generated_store(env_name, all_resources)
        self._resources_cache[cache_key] = (
            all_resources,
            copy.deepcopy(self.provider_centric._pending_package_events),
        )
        return [r.model_copy(deep=True) for r in all_resources]

    def get_package_events(self) -> dict[str, list[dict[str, Any]]]:
        """Return accumulated package events from last resource load.

        Package events are discovered during resource loading and buffered
        in the ProviderCentricLoader. This method retrieves and clears them.

        Returns:
            Dict mapping event type names to handler configs
        """
        return self.provider_centric.get_package_events()

    def get_package_handler_configs(
        self, env_name: str, package_name: str
    ) -> dict[str, list[dict[str, Any]]]:
        """Return a package's package-level event handlers without draining the buffer.

        Args:
            env_name: Environment name.
            package_name: Package whose handlers to return.

        Returns:
            Deep copies of the package's handler configs, keyed by event name as declared.
        """
        cache_key = (env_name, active_host_key_scope())
        if cache_key not in self._resources_cache:
            self.get_all_resources_all_providers(env_name)
        _resources, events = self._resources_cache[cache_key]
        result: dict[str, list[dict[str, Any]]] = {}
        for event_name, handlers in copy.deepcopy(events).items():
            mine = [h for h in handlers if h.get("_package") == package_name]
            if mine:
                result[event_name] = mine
        return result

    def config_digest(self, env_name: str, key: bytes) -> str:
        """Return a keyed digest of the files an apply of *env_name* reads (#2083).

        Covers ``envs/<env>`` recursively, the top-level files of ``envs/`` and the blueprints
        directory, by path and content. Saving a file with the same content is not a change;
        an edit, an added file or a removed file is. Editor swap, backup and lock files,
        hidden files (``.sops.yaml`` excepted), ``.git`` and ``__pycache__`` are left out. A
        file that cannot be read counts as unreadable, so it differs from a readable one.

        Args:
            env_name: Environment name.
            key: Per-run key; the digest reveals nothing about the content.

        Returns:
            A hexadecimal HMAC-SHA256.
        """
        digest = hmac.new(key, digestmod=hashlib.sha256)
        scopes = (
            ("env", self.base_dir / env_name, True),
            ("base", self.base_dir, False),
            ("blueprints", self._blueprint_resolver.blueprints_dir, True),
        )
        for label, root, recursive in scopes:
            digest.update(f"[{label}]\0".encode())
            for path in _digest_files(root, recursive=recursive):
                digest.update(path.relative_to(root).as_posix().encode() + b"\0")
                try:
                    content = hashlib.sha256(path.read_bytes()).digest()
                except OSError:
                    content = b"unreadable"
                digest.update(content + b"\0")
        return digest.hexdigest()

    def list_environments(self) -> list[str]:
        """List all available environments.

        Returns:
            List of environment names
        """
        if not self.base_dir.exists():
            return []

        return [d.name for d in self.base_dir.iterdir() if d.is_dir()]

    def validate_environment(self, env_name: str) -> bool:
        """Validate that an environment exists and has proper structure.

        Args:
            env_name: Environment name to validate

        Returns:
            True if valid, False otherwise
        """
        env_dir = self.base_dir / env_name
        if not env_dir.exists():
            self._log_warning(f"Environment directory not found: {env_dir}")
            return False

        env_file = env_dir / "settings.yaml"
        is_valid = env_file.exists()

        if is_valid:
            self._log_debug(f"Environment {env_name} is valid")
        else:
            self._log_warning(f"Environment {env_name} missing settings.yaml")

        return is_valid

    @property
    def blueprint_resolver(self) -> BlueprintResolver:
        """The resolver packages use for their ``blueprint:`` references."""
        return self._blueprint_resolver

    def list_package_manifests(self, env_name: str) -> list[tuple[str | None, PackageManifest]]:
        """List every package in an environment with the provider it targets.

        Covers provider-scoped packages (``envs/<env>/<provider>/<package>/``) and
        env-root packages (``envs/<env>/<package>/``). Manifests are parsed but not
        loaded, so blueprints are not resolved and no resource file is rendered.

        Args:
            env_name: Environment name

        Returns:
            ``(provider, manifest)`` pairs. The provider is the manifest's
            ``provider:`` when set, else the provider directory; it is ``None``
            for an env-root package that names no provider.
        """
        return [(provider, manifest) for _dir, provider, manifest in self._iter_packages(env_name)]

    def _iter_packages(self, env_name: str) -> list[tuple[Path, str | None, PackageManifest]]:
        """Discover every package as ``(directory, provider, manifest)``."""
        found: list[tuple[Path, str | None, PackageManifest]] = []
        for provider_name in sorted(self.provider_centric.discover_providers(env_name)):
            for package_dir in self._package_loader.discover_packages(env_name, provider_name):
                manifest = self._package_loader._parse_manifest(
                    package_dir / PackageLoader.MANIFEST_FILENAME
                )
                found.append((package_dir, manifest.provider or provider_name, manifest))
        for package_dir in self._package_loader.discover_env_root_packages(env_name):
            manifest = self._package_loader._parse_manifest(
                package_dir / PackageLoader.MANIFEST_FILENAME
            )
            found.append((package_dir, manifest.provider, manifest))
        return found

    def list_blueprint_package_resources(
        self, env_name: str
    ) -> list[tuple[str | None, PackageManifest, set[str] | None]]:
        """List the packages that use a blueprint with the resource names each declares.

        Args:
            env_name: Environment name

        Returns:
            ``(provider, manifest, resource_names)`` per blueprint package. The
            names are ``None`` when the package has no provider, so its resources
            cannot be loaded and the caller must treat it as possibly matching.
        """
        result: list[tuple[str | None, PackageManifest, set[str] | None]] = []
        for package_dir, provider, manifest in self._iter_packages(env_name):
            if not manifest.blueprint:
                continue
            if provider is None:
                result.append((provider, manifest, None))
                continue
            resources, _, _vars = self._package_loader.load_package(package_dir, provider, env_name)
            result.append((provider, manifest, {r.name for r in resources}))
        return result

    @staticmethod
    def _non_empty_package_names(package_name: str, resources: list[ResourceConfig]) -> list[str]:
        """Return the unique resource names of a package, refusing an empty one."""
        names = list(dict.fromkeys(r.name for r in resources))
        if not names:
            raise ResourceFilterError(
                f"Package '{package_name}' declares no resources, so there is nothing to "
                f"select. An empty selection would act on the whole environment; restore "
                f"the package's resources or drop -p/--package."
            )
        return names

    def resolve_package_filter(self, env_name: str, package_name: str) -> list[str]:
        """Resolve a package name to a list of unique resource names.

        Searches both provider-scoped and env-root packages for a package
        whose manifest name matches *package_name*, then returns the names
        of all resources declared by that package.

        Args:
            env_name: Environment name
            package_name: Package name to resolve

        Returns:
            List of unique resource names belonging to the package

        Raises:
            PackageNotFoundError: If no package with the given name is found
            ResourceFilterError: If the package declares no resources. An empty
                filter means "no filter" to every layer, so it would otherwise
                widen a destroy to the whole environment (#1153).
        """
        # Check provider-scoped packages
        discovered_providers = self.provider_centric.discover_providers(env_name)
        for provider_name in discovered_providers:
            for package_dir in self._package_loader.discover_packages(env_name, provider_name):
                manifest = self._package_loader._parse_manifest(
                    package_dir / PackageLoader.MANIFEST_FILENAME
                )
                if manifest.name == package_name:
                    effective_provider = manifest.provider or provider_name
                    pkg_resources, _, _pkg_vars = self._package_loader.load_package(
                        package_dir, effective_provider, env_name
                    )
                    return self._non_empty_package_names(package_name, pkg_resources)

        # Check env-root packages
        for package_dir in self._package_loader.discover_env_root_packages(env_name):
            manifest = self._package_loader._parse_manifest(
                package_dir / PackageLoader.MANIFEST_FILENAME
            )
            if manifest.name == package_name:
                if not manifest.provider:
                    continue
                pkg_resources, _, _pkg_vars = self._package_loader.load_package(
                    package_dir, manifest.provider, env_name
                )
                return self._non_empty_package_names(package_name, pkg_resources)

        raise PackageNotFoundError(
            f"Package '{package_name}' not found in environment '{env_name}'"
        )

    def cleanup(self) -> None:
        """Cleanup resources (required by BaseManager).

        Only the in-memory caches need releasing; ConfigManager keeps no
        persistent connections or file handles.
        """
        # Not clear_cache(): the shared environments still serve the other managers.
        self._env_cache.clear()
        self._resources_cache.clear()
        self._log_debug("ConfigManager cleanup complete")
