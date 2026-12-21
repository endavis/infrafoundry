"""Hook manager for executing lifecycle hooks."""

from __future__ import annotations

import os
import re
import subprocess  # nosec B404  # required for running user scripts
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from infrafoundry.core.base_manager import PathBasedManager
from infrafoundry.core.hooks.models import HookConfig, HookResult, HooksConfig
from infrafoundry.core.secrets.secret_manager import SecretManager

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig
    from infrafoundry.core.events import EventManager


class HookExecutionError(Exception):
    """Raised when a hook execution fails and continue_on_error is False."""

    def __init__(self, message: str, result: HookResult) -> None:
        """Initialize hook execution error.

        Args:
            message: Error description
            result: The HookResult containing execution details
        """
        super().__init__(message)
        self.result = result


class HookSecretError(Exception):
    """Raised when a ``{{ secrets.<path> }}`` template in a hook's ``env`` cannot be resolved.

    The message names the ``env`` key, the template and the path, never a secret value.
    """


class HookManager(PathBasedManager):
    """Manages execution of lifecycle hooks.

    Hooks are user-defined scripts that run at specific points during
    infrastructure operations. The manager handles:
    - Script path resolution relative to environment directory
    - Environment variable injection (INFRAFOUNDRY_*, custom vars)
    - Secret template resolution ({{ secrets.a.b }}, a dotted path into the environment's
      ``secrets.yaml``, as event handlers resolve it); an unresolved template fails the hook
    - Timeout enforcement
    - stdout/stderr capture and logging
    """

    # Pattern to match {{ secrets.key }} or {{ secrets.key.subkey }}
    SECRET_PATTERN = re.compile(r"\{\{\s*secrets\.([a-zA-Z0-9_.]+)\s*\}\}")

    def __init__(
        self,
        config_base_dir: Path,
        secret_manager_factory: Callable[[str], SecretManager],
        event_manager: EventManager | None = None,
        env_config_loader: Callable[[str], EnvironmentConfig] | None = None,
    ) -> None:
        """Initialize hook manager.

        Args:
            config_base_dir: Base directory for configuration (contains envs/)
            secret_manager_factory: Factory function to create SecretManager for an environment
            event_manager: Optional event manager for emitting hook lifecycle events
            env_config_loader: Loads an environment's config with its decrypted ``secrets.yaml``;
                resolves ``{{ secrets.a.b }}`` templates. Without it only the deprecated
                ``<file>.yaml`` lookup is available.
        """
        super().__init__()
        self.config_base_dir = config_base_dir
        self._secret_manager_factory = secret_manager_factory
        self._event_manager = event_manager
        self._env_config_loader = env_config_loader

    def execute_environment_hooks(
        self,
        env_name: str,
        stage: str,
        hooks_config: HooksConfig | None,
    ) -> list[HookResult]:
        """Execute environment-level hooks for a lifecycle stage.

        Args:
            env_name: Environment name
            stage: Lifecycle stage (e.g., "before_plan", "after_destroy")
            hooks_config: Hooks configuration from environment settings

        Returns:
            List of HookResult objects for each executed hook

        Raises:
            HookExecutionError: If a hook fails and continue_on_error is False
        """
        if not hooks_config:
            return []

        hooks = getattr(hooks_config, stage, [])
        if not hooks:
            return []

        env_dir = self.config_base_dir / "envs" / env_name
        self._log_info(f"Executing {len(hooks)} environment hook(s) for {stage}")

        return self._execute_hooks(
            hooks=hooks,
            env_name=env_name,
            stage=stage,
            working_dir=env_dir,
            resource_name=None,
            provider_name=None,
        )

    def execute_resource_hooks(
        self,
        env_name: str,
        stage: str,
        resource_name: str,
        provider_name: str,
        hooks_config: HooksConfig | None,
    ) -> list[HookResult]:
        """Execute resource-level hooks for a lifecycle stage.

        Args:
            env_name: Environment name
            stage: Lifecycle stage (e.g., "before_plan", "after_destroy")
            resource_name: Name of the resource
            provider_name: Name of the provider
            hooks_config: Hooks configuration from resource config

        Returns:
            List of HookResult objects for each executed hook

        Raises:
            HookExecutionError: If a hook fails and continue_on_error is False
        """
        if not hooks_config:
            return []

        hooks = getattr(hooks_config, stage, [])
        if not hooks:
            return []

        env_dir = self.config_base_dir / "envs" / env_name
        self._log_info(f"Executing {len(hooks)} resource hook(s) for {stage} on {resource_name}")

        return self._execute_hooks(
            hooks=hooks,
            env_name=env_name,
            stage=stage,
            working_dir=env_dir,
            resource_name=resource_name,
            provider_name=provider_name,
        )

    def _execute_hooks(
        self,
        hooks: list[HookConfig],
        env_name: str,
        stage: str,
        working_dir: Path,
        resource_name: str | None,
        provider_name: str | None,
    ) -> list[HookResult]:
        """Execute a list of hooks.

        Args:
            hooks: List of hook configurations to execute
            env_name: Environment name
            stage: Lifecycle stage
            working_dir: Working directory for script execution
            resource_name: Resource name (None for environment-level hooks)
            provider_name: Provider name (None for environment-level hooks)

        Returns:
            List of HookResult objects

        Raises:
            HookExecutionError: If a hook fails and continue_on_error is False
        """
        results: list[HookResult] = []

        for hook in hooks:
            result = self._execute_single_hook(
                hook=hook,
                env_name=env_name,
                stage=stage,
                working_dir=working_dir,
                resource_name=resource_name,
                provider_name=provider_name,
            )
            results.append(result)

            if not result.success and not hook.continue_on_error:
                error_msg = f"Hook '{hook.script}' failed: {result.error_message or result.stderr}"
                self._log_error(error_msg)
                raise HookExecutionError(error_msg, result)

        return results

    def _execute_single_hook(
        self,
        hook: HookConfig,
        env_name: str,
        stage: str,
        working_dir: Path,
        resource_name: str | None,
        provider_name: str | None,
    ) -> HookResult:
        """Execute a single hook script.

        Args:
            hook: Hook configuration
            env_name: Environment name
            stage: Lifecycle stage
            working_dir: Working directory for script execution
            resource_name: Resource name (None for environment-level hooks)
            provider_name: Provider name (None for environment-level hooks)

        Returns:
            HookResult with execution details
        """
        script_path = working_dir / hook.script

        # Validate script exists
        if not script_path.exists():
            return HookResult(
                script=hook.script,
                success=False,
                exit_code=-1,
                stdout="",
                stderr="",
                duration_seconds=0.0,
                timed_out=False,
                error_message=f"Script not found: {script_path}",
            )

        # Validate script is executable
        if not os.access(script_path, os.X_OK):
            return HookResult(
                script=hook.script,
                success=False,
                exit_code=-1,
                stdout="",
                stderr="",
                duration_seconds=0.0,
                timed_out=False,
                error_message=f"Script not executable: {script_path}",
            )

        # Prepare environment variables; an unresolved secret template fails the hook
        try:
            env = self._prepare_environment(
                hook=hook,
                env_name=env_name,
                stage=stage,
                working_dir=working_dir,
                resource_name=resource_name,
                provider_name=provider_name,
            )
        except HookSecretError as exc:
            return HookResult(
                script=hook.script,
                success=False,
                exit_code=-1,
                stdout="",
                stderr="",
                duration_seconds=0.0,
                timed_out=False,
                error_message=str(exc),
            )

        # Build event data for hook lifecycle events
        hook_event_data: dict[str, Any] = {
            "script": hook.script,
            "stage": stage,
            "description": hook.description,
        }
        if resource_name:
            hook_event_data["resource_name"] = resource_name
        if provider_name:
            hook_event_data["provider_name"] = provider_name

        # Log execution
        desc = hook.description or hook.script
        if resource_name:
            self._log_info(f"Running hook: {desc} (resource: {resource_name})")
        else:
            self._log_info(f"Running hook: {desc}")

        # Emit HOOK_STARTED event
        self._emit_hook_event("HOOK_STARTED", env_name, hook_event_data)

        # Execute script
        start_time = time.monotonic()
        hook_result: HookResult
        try:
            result = subprocess.run(  # operator-configured hook script, list argv, no shell
                [str(script_path)],
                cwd=working_dir,
                env=env,
                capture_output=True,
                text=True,
                timeout=hook.timeout,
            )
            duration = time.monotonic() - start_time

            hook_result = HookResult(
                script=hook.script,
                success=result.returncode == 0,
                exit_code=result.returncode,
                stdout=result.stdout,
                stderr=result.stderr,
                duration_seconds=duration,
                timed_out=False,
                error_message=None if result.returncode == 0 else f"Exit code: {result.returncode}",
            )

        except subprocess.TimeoutExpired as e:
            duration = time.monotonic() - start_time
            hook_result = HookResult(
                script=hook.script,
                success=False,
                exit_code=-1,
                stdout=e.stdout.decode() if e.stdout else "",
                stderr=e.stderr.decode() if e.stderr else "",
                duration_seconds=duration,
                timed_out=True,
                error_message=f"Timeout after {hook.timeout} seconds",
            )

        except PermissionError:
            duration = time.monotonic() - start_time
            hook_result = HookResult(
                script=hook.script,
                success=False,
                exit_code=-1,
                stdout="",
                stderr="",
                duration_seconds=duration,
                timed_out=False,
                error_message=f"Permission denied: {script_path}",
            )

        except OSError as e:
            duration = time.monotonic() - start_time
            hook_result = HookResult(
                script=hook.script,
                success=False,
                exit_code=-1,
                stdout="",
                stderr="",
                duration_seconds=duration,
                timed_out=False,
                error_message=f"OS error: {e}",
            )

        # Emit HOOK_COMPLETED or HOOK_FAILED event
        result_event_data = {
            **hook_event_data,
            "success": hook_result.success,
            "exit_code": hook_result.exit_code,
            "duration_seconds": hook_result.duration_seconds,
            "timed_out": hook_result.timed_out,
        }
        if hook_result.error_message:
            result_event_data["error_message"] = hook_result.error_message

        event_type = "HOOK_COMPLETED" if hook_result.success else "HOOK_FAILED"
        self._emit_hook_event(event_type, env_name, result_event_data)

        return hook_result

    def _prepare_environment(
        self,
        hook: HookConfig,
        env_name: str,
        stage: str,
        working_dir: Path,
        resource_name: str | None,
        provider_name: str | None,
    ) -> dict[str, str]:
        """Prepare environment variables for hook execution.

        Injects INFRAFOUNDRY_* variables and resolves secret templates
        in custom environment variables.

        Args:
            hook: Hook configuration
            env_name: Environment name
            stage: Lifecycle stage
            working_dir: Working directory
            resource_name: Resource name (None for environment-level hooks)
            provider_name: Provider name (None for environment-level hooks)

        Returns:
            Complete environment variable dictionary

        Raises:
            HookSecretError: If a secret template in the hook's ``env`` does not resolve
        """
        # Start with current environment
        env = os.environ.copy()

        # Add InfraFoundry-specific variables
        env["INFRAFOUNDRY_ENV"] = env_name
        env["INFRAFOUNDRY_CONFIG_DIR"] = str(working_dir)
        env["INFRAFOUNDRY_EVENT"] = stage

        if resource_name:
            env["INFRAFOUNDRY_RESOURCE"] = resource_name

        if provider_name:
            env["INFRAFOUNDRY_PROVIDER"] = provider_name

        # Resolve custom environment variables with secret templates
        templated = {k: v for k, v in hook.env.items() if self.SECRET_PATTERN.search(v)}
        env_config = self._load_env_config(templated, env_name) if templated else None
        for key, value in hook.env.items():
            if key in templated:
                env[key] = self._resolve_secret_templates(value, env_name, key, env_config)
            else:
                env[key] = value

        return env

    def _load_env_config(
        self, templated: dict[str, str], env_name: str
    ) -> EnvironmentConfig | None:
        """Load the environment config holding the decrypted ``secrets.yaml``.

        Args:
            templated: The ``env`` entries that hold secret templates (never empty)
            env_name: Environment name

        Returns:
            The config, or None when no loader was given (only the deprecated lookup runs)

        Raises:
            HookSecretError: If the environment cannot be loaded; the message has no value
        """
        if self._env_config_loader is None:
            return None
        key, value = next(iter(templated.items()))
        match = self.SECRET_PATTERN.search(value)
        label = match.group(0) if match else "{{ secrets... }}"
        try:
            return self._env_config_loader(env_name)
        except Exception as exc:
            raise HookSecretError(
                f"env '{key}': '{label}': cannot load environment '{env_name}' "
                f"({type(exc).__name__})"
            ) from None

    def _resolve_secret_templates(
        self, value: str, env_name: str, key: str, env_config: EnvironmentConfig | None
    ) -> str:
        """Resolve ``{{ secrets.a.b }}`` templates in a value.

        ``a.b`` is a dotted path into the environment's ``secrets.yaml``, the same lookup
        event handlers use. A path missing there falls back, with a deprecation warning, to
        key ``b`` in the legacy file ``a.yaml`` of the secrets directory.

        Args:
            value: String that holds secret templates
            env_name: Environment name for secret lookup
            key: The ``env`` key the value belongs to, for error messages
            env_config: The environment config with decrypted secrets, if a loader was given

        Returns:
            Value with every template replaced

        Raises:
            HookSecretError: If a path resolves nowhere; the message never has a value
        """
        from infrafoundry.secrets.environment import SecretRefLookup

        lookup = SecretRefLookup(env_config) if env_config is not None else None

        def replace_secret(match: re.Match[str]) -> str:
            secret_path = match.group(1)
            if lookup is not None:
                try:
                    return lookup.lookup(secret_path)
                except KeyError:
                    pass
            legacy = self._legacy_secret(secret_path, env_name)
            if legacy is not None:
                self._log_warning(
                    f"Hook env '{key}': '{match.group(0)}' resolved from the legacy "
                    f"'{secret_path.split('.', 1)[0]}.yaml' secrets file; this lookup is "
                    "deprecated, move the value into the environment's secrets.yaml"
                )
                return legacy
            raise HookSecretError(
                f"env '{key}': '{match.group(0)}': secret path '{secret_path}' is not "
                f"present in env '{env_name}' secrets"
            )

        try:
            return self.SECRET_PATTERN.sub(replace_secret, value)
        finally:
            if lookup is not None:
                lookup.close()

    def _legacy_secret(self, secret_path: str, env_name: str) -> str | None:
        """Look ``a.b`` up as key ``b`` in the legacy ``a.yaml`` secrets file (deprecated).

        Args:
            secret_path: Dotted path from the template
            env_name: Environment name

        Returns:
            The value as a string, or None when the file or key is missing or unreadable
        """
        parts = secret_path.split(".", 1)
        if len(parts) == 1:
            return None
        try:
            secret_manager = self._secret_manager_factory(env_name)
            return str(secret_manager.get_secret(f"{parts[0]}.yaml", parts[1]))
        except Exception:
            # Missing file, missing key or decrypt failure: the caller reports the path only
            return None

    def cleanup(self) -> None:
        """Clean up resources (required by BaseManager)."""
        self._log_debug("HookManager cleanup complete")

    def _emit_hook_event(
        self,
        event_type_name: str,
        env_name: str,
        data: dict[str, Any],
    ) -> None:
        """Emit a hook lifecycle event if event_manager is configured.

        Args:
            event_type_name: Name of the event type (e.g., "HOOK_STARTED")
            env_name: Environment name
            data: Event data payload
        """
        if not self._event_manager:
            return

        # Import here to avoid circular imports at module level
        from infrafoundry.core.events import EventType

        event_type = getattr(EventType, event_type_name, None)
        if event_type:
            self._event_manager.emit_event(event_type, env_name, data)
