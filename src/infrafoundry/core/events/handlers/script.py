"""Shell script handler for events."""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import json
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess  # nosec B404  # required for running user scripts
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, override

import jinja2

from infrafoundry.core.config.filters import create_jinja2_env
from infrafoundry.core.events.context import EventContext, EventResult
from infrafoundry.core.events.handlers.base import BaseHandler
from infrafoundry.core.events.handlers.secret_uris import SecretUriError, lookup_secret_uris
from infrafoundry.core.ssh_options import STRICT_HOST_KEY_ARGS, STRICT_HOST_KEY_OPTS, host_key_hint
from infrafoundry.core.warnings import emit_warning
from infrafoundry.secrets.resolver import is_secret_uri

if TYPE_CHECKING:
    from rich.console import Console

    from infrafoundry.core.config.models import EnvironmentConfig

logger = logging.getLogger(__name__)


# Kept under its original name for the handler's own error handling.
_EnvSecretError = SecretUriError


# Scalar, path-free context variables copied from the local environment to the
# jumphost run, with the same values as a local run.
_JUMPHOST_CONTEXT_ENV: tuple[str, ...] = (
    "INFRAFOUNDRY_ENV",
    "INFRAFOUNDRY_EVENT",
    "INFRAFOUNDRY_PROVIDER",
    "INFRAFOUNDRY_RESOURCE",
    "INFRAFOUNDRY_RUNNER",
    "INFRAFOUNDRY_PHASE",
    "INFRAFOUNDRY_DEPLOYMENT_ID",
    "INFRAFOUNDRY_TARGET_RESOURCES",
)

# Every ``INFRAFOUNDRY_*`` name a script can see on a jumphost run.
# ``INFRAFOUNDRY_VAR_<key>`` is separate (one per scalar package variable).
# ``INFRAFOUNDRY_CONFIG_DIR`` and ``INFRAFOUNDRY_INVENTORY`` are deliberately
# left out: they point into the operator's config repo, which is not copied.
JUMPHOST_FORWARDED_ENV: frozenset[str] = frozenset(
    {
        "INFRAFOUNDRY_ON_JUMPHOST",
        "INFRAFOUNDRY_PACKAGE_VARS",
        "INFRAFOUNDRY_WARNINGS_FILE",
        "INFRAFOUNDRY_BLUEPRINT_DIR",
        "INFRAFOUNDRY_PACKAGE_DIR",
        *_JUMPHOST_CONTEXT_ENV,
    }
)

_ENV_KEY_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")

_TERMINATE_GRACE_SECONDS = 10


def _with_host_key_hint(reason: str, stderr: str, host: str) -> str:
    """Append the host-key fix hint to *reason* when ssh's *stderr* reports a host-key failure."""
    hint = host_key_hint(stderr or "", host)
    return f"{reason}\n{hint}" if hint else reason


def _terminate_process_group(
    process: subprocess.Popen[str], grace: float = _TERMINATE_GRACE_SECONDS
) -> None:
    """Terminate a script's whole process group, then reap the script.

    The script is started in its own session, so its pid is the process group
    id. SIGTERM goes to the group first; after ``grace`` seconds SIGKILL goes
    to the group as well, so children that ignored SIGTERM or outlived the
    script are reached too.

    Args:
        process: The script process, started with ``start_new_session=True``.
        grace: Seconds to wait after SIGTERM before sending SIGKILL.
    """
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except PermissionError:
        process.kill()
        process.wait()
        return
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=grace)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        process.kill()
    process.wait()


def _build_remote_bash(
    remote_dir: str,
    script_name: str,
    warnings_file: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    pid_file: str | None = None,
) -> str:
    """Build the remote bash invocation used by jumphost reexec.

    The wrapper:
    - Fails fast if ``python3`` is missing on the jumphost. Python 3 is a
      hard requirement for ansible and is present in the base install of
      every modern Linux distro, making it strictly more portable than
      ``jq`` (which is not installed by default on Debian/Ubuntu).
    - Reads the full package-vars JSON blob from stdin into
      ``INFRAFOUNDRY_PACKAGE_VARS`` (no secrets on the ssh command line).
    - Re-exports each scalar entry as ``INFRAFOUNDRY_VAR_<key>`` so remote
      scripts see the same env var contract as local execution
      (``script.py:528-531``). Null-delimited python output keeps values
      with newlines/tabs/equals-signs intact.
    - Sets ``INFRAFOUNDRY_ON_JUMPHOST=1`` so blueprint shell helpers that
      implement their own reexec self-deactivate.
    - When ``warnings_file`` is provided, seeds that file on the remote
      side (``: > <path>``) and exports ``INFRAFOUNDRY_WARNINGS_FILE`` so
      the remote script can append JSONL records that the orchestrator
      later scp's back and folds into the local summary.

    - Exports each entry of ``env`` (shell-quoted) before running the script.
    - When ``pid_file`` is provided, the wrapper shell writes its own pid to
      that file first, so a second ssh can later signal its process group.

    Args:
        remote_dir: Absolute path of the rsynced script root on the jumphost.
        script_name: Path of the script relative to ``remote_dir``.
        warnings_file: Optional absolute path on the jumphost where remote
            code should append non-fatal warning JSONL records. When
            ``None``, no warnings plumbing is emitted (keeps existing
            callers that don't collect warnings simple).
        env: Extra variables to export on the remote side. Keys must match
            ``[A-Z_][A-Z0-9_]*``.
        pid_file: Optional absolute remote path that receives the wrapper
            shell's pid (``echo $$ > <path>``).

    Returns:
        A single bash command string to pass to ``ssh``.

    Raises:
        ValueError: If an ``env`` key is not a valid variable name.
    """
    env_setup = ""
    for key, value in (env or {}).items():
        if not _ENV_KEY_RE.match(key):
            raise ValueError(f"invalid environment variable name: {key!r}")
        env_setup += f"export {key}={shlex.quote(value)}; "
    if warnings_file:
        # Seed the file first so scp-back always finds something to copy,
        # and export INFRAFOUNDRY_WARNINGS_FILE for the inner script (and
        # any nested subprocesses) to pick up.
        warnings_setup = (
            f': > "{warnings_file}"; export INFRAFOUNDRY_WARNINGS_FILE="{warnings_file}"; '
        )
    else:
        warnings_setup = ""

    pid_setup = f"echo $$ > {shlex.quote(pid_file)}; " if pid_file else ""

    return (
        f"{pid_setup}"
        "command -v python3 >/dev/null 2>&1 || { "
        'echo "infrafoundry: python3 is required on the jumphost '
        'to expand INFRAFOUNDRY_VAR_* env vars" >&2; exit 127; }; '
        f"{warnings_setup}"
        f"{env_setup}"
        'INFRAFOUNDRY_ON_JUMPHOST=1 INFRAFOUNDRY_PACKAGE_VARS="$(cat)"; '
        "export INFRAFOUNDRY_ON_JUMPHOST INFRAFOUNDRY_PACKAGE_VARS; "
        'while IFS= read -r -d "" entry; do '
        'k="${entry%%=*}"; v="${entry#*=}"; '
        'export "INFRAFOUNDRY_VAR_$k=$v"; '
        "done < <("
        'printf %s "$INFRAFOUNDRY_PACKAGE_VARS" | '
        "python3 -c '"
        "import json,sys;"
        "d=json.load(sys.stdin);"
        '[sys.stdout.buffer.write(f"{k}={v}\\0".encode()) '
        "for k,v in d.items() "
        "if not isinstance(v,(dict,list))]"
        "'"
        "); "
        f"bash {shlex.quote(f'{remote_dir}/{script_name}')}"
    )


class ScriptHandler(BaseHandler):
    """Handler that executes a shell script.

    Configuration:
        script: Path to script (relative to environment directory)
        env: Additional environment variables
        timeout: Maximum execution time in seconds (default: 300). On expiry
            the script's whole process group gets SIGTERM, then SIGKILL after
            10 seconds. On a jumphost run a second ssh signals the remote
            process group (best effort).
        continue_on_error: If True, don't abort on failure (default: False)
        description: Optional description for logging
        outputs: Optional list of artifact files the script produces, to be
            pulled back to the operator's workstation after a successful run.
            Each entry is ``{source: <path>, dest: <path>}``. Both fields are
            Jinja2-rendered against the package variables, and both must
            resolve to absolute paths (``/...`` or ``~/...``). During jumphost
            reexec the ``source`` is scp'd from the jumphost; during local
            execution it is copied with ``shutil.copy2``. All pull-back
            failures (missing source, scp error, permission denied) are
            non-fatal and logged as warnings via
            ``INFRAFOUNDRY_WARNINGS_FILE``. An entry whose source and dest both
            render empty is skipped silently, for optional outputs. An entry
            may set ``create_parent: false`` (default ``true``): the framework
            then never creates the destination's parent directory, and a
            missing parent fails the handler (before the script runs, and
            again at copy-back) instead of being created. See
            ``docs/development/event-system.md`` for details.
        config_repo_paths: Optional list of package variable names holding a
            path into the operator's config repo. Before the script runs (and
            before any jumphost rsync) each named, non-empty variable is
            resolved on the operator host: relative paths are joined to the
            config repo root, ``~``/absolute paths are expanded, and the
            resolved result must lie under the repo root or the handler fails
            and nothing runs. A valid path replaces the variable with its
            absolute form. A handler that declares the key also accepts
            config-repo-relative ``source``/``dest`` in ``outputs``.

    Environment variables injected:
        INFRAFOUNDRY_ENV: Environment name
        INFRAFOUNDRY_EVENT: Event type
        INFRAFOUNDRY_PROVIDER: Provider name (if applicable)
        INFRAFOUNDRY_RESOURCE: Resource name (if applicable)
        INFRAFOUNDRY_RUNNER: Runner name (if applicable, e.g., "terraform")
        INFRAFOUNDRY_PHASE: Workflow phase (if applicable, e.g., "plan", "apply", "destroy")
        INFRAFOUNDRY_CONFIG_DIR: Path to environment config directory
        INFRAFOUNDRY_PACKAGE_DIR: Path to consuming env package directory (if applicable)
        INFRAFOUNDRY_BLUEPRINT_DIR: Path to blueprint directory (if dispatched from blueprint)
        INFRAFOUNDRY_PACKAGE_VARS: JSON string of all package variables (if available)
        INFRAFOUNDRY_VAR_<key>: Individual package variable values (if available)
        On jumphost runs only ``JUMPHOST_FORWARDED_ENV`` is available:
        ``BLUEPRINT_DIR`` is the rsynced remote copy, ``PACKAGE_DIR`` is an
        empty per-run scratch directory, ``CONFIG_DIR``, ``INVENTORY`` and the
        handler's ``env:`` block are not forwarded.

        INFRAFOUNDRY_WARNINGS_FILE: Path to the per-apply JSONL warnings file
            (forwarded from the current process; on jumphost reexec the remote
            wrapper points this at a file under the remote tmp dir and the
            contents are scp'd back into the orchestrator's warnings summary).
            Scripts can append non-fatal warnings as one JSON object per line:
            ``echo '{"source":"x","message":"y"}' >> "$INFRAFOUNDRY_WARNINGS_FILE"``.

    Example config:
        type: script
        script: scripts/notify-slack.sh
        timeout: 60
        env:
          SLACK_CHANNEL: "#infra"
          DEPLOY_TOKEN: "secret://sops/deploy/token"

    An ``env`` value that is a whole ``secret://<backend>/<key>`` URI is resolved
    when the handler runs (``sops`` and, when the environment configures
    it, ``bitwarden``; never ``env``). The value only ever goes into the
    script's environment, and is never logged. Package variables that are whole
    URIs are resolved the same way, so ``INFRAFOUNDRY_VAR_<key>``,
    ``INFRAFOUNDRY_PACKAGE_VARS`` and the jumphost stdin JSON carry the resolved
    value; embedded or nested URIs are passed through unchanged.

    Example with outputs (jumphost-executed blueprint writes a kubeconfig
    on the jumphost; framework scp's it back to the operator)::

        type: script
        script: scripts/proxmox/k3s-post-terraform.sh
        outputs:
          - source: "/tmp/k3s-{{ cluster_name }}/kubeconfig.yaml"
            dest:   "{{ kubeconfig_local_path }}"
    """

    # Pattern to match {{ secrets.key }} or {{ secrets.key.subkey }}
    SECRET_PATTERN = re.compile(r"\{\{\s*secrets\.([a-zA-Z0-9_.]+)\s*\}\}")

    def __init__(
        self,
        config: dict[str, Any],
        config_base_dir: Path | None = None,
        secret_resolver: Any | None = None,
        console: Console | None = None,
        env_config_loader: Callable[[str], EnvironmentConfig] | None = None,
    ) -> None:
        """Initialize script handler.

        Args:
            config: Handler configuration
            config_base_dir: Base directory for config (contains envs/)
            secret_resolver: Optional callable to resolve secrets
            console: Rich console for real-time output streaming
            env_config_loader: Loads an environment's config with decrypted secrets, used to
                resolve ``secret://`` values in the ``env`` block
        """
        super().__init__(config)
        self.config_base_dir = config_base_dir or Path.cwd()
        self.secret_resolver = secret_resolver
        self.console = console
        self.env_config_loader = env_config_loader

    @override
    def validate_config(self) -> list[str]:
        """Validate handler configuration."""
        errors: list[str] = []

        if "script" not in self.config:
            errors.append("Script handler requires 'script' field")

        timeout = self.config.get("timeout", 300)
        if not isinstance(timeout, int) or timeout < 1 or timeout > 14400:
            errors.append("Timeout must be an integer between 1 and 14400")

        repo_paths = self.config.get("config_repo_paths")
        if repo_paths is not None and (
            not isinstance(repo_paths, list)
            or not all(isinstance(n, str) and n for n in repo_paths)
        ):
            errors.append("config_repo_paths must be a list of non-empty variable names")

        # Structural validation of optional outputs: list of dicts each with
        # string ``source`` and ``dest`` keys. The absolute-path check is
        # deferred to execute-time since the values may be Jinja2-templated
        # and need the runtime package variables to resolve.
        outputs = self.config.get("outputs")
        if outputs is not None:
            if not isinstance(outputs, list):
                errors.append("outputs must be a list")
            else:
                for idx, entry in enumerate(outputs):
                    if not isinstance(entry, dict):
                        errors.append(f"outputs[{idx}] must be a mapping")
                        continue
                    source = entry.get("source")
                    dest = entry.get("dest")
                    if not isinstance(source, str) or not source:
                        errors.append(f"outputs[{idx}] requires a non-empty 'source' string")
                    if not isinstance(dest, str) or not dest:
                        errors.append(f"outputs[{idx}] requires a non-empty 'dest' string")
                    if "create_parent" in entry and not isinstance(entry["create_parent"], bool):
                        errors.append(f"outputs[{idx}] 'create_parent' must be true or false")

        return errors

    @override
    def execute(self, context: EventContext) -> EventResult:
        """Execute the script handler.

        Args:
            context: Event context

        Returns:
            EventResult with script output
        """
        env_dir = self.config_base_dir / "envs" / context.environment
        raw_script = self.config["script"]

        # Resolve script path: absolute paths (from blueprint resolution)
        # are used directly; relative paths are resolved against env_dir
        script_candidate = Path(raw_script)
        script_path = script_candidate if script_candidate.is_absolute() else env_dir / raw_script

        # Determine working directory: blueprint dir if set, else env_dir
        blueprint_dir_str = self.config.get("_blueprint_dir")
        working_dir = Path(blueprint_dir_str) if blueprint_dir_str else env_dir

        # Validate script exists
        if not script_path.exists():
            return EventResult(
                success=False,
                reason=f"Script not found: {script_path}",
                handler_name=self.name,
            )

        # Validate script is executable
        if not os.access(script_path, os.X_OK):
            return EventResult(
                success=False,
                reason=f"Script not executable: {script_path}",
                handler_name=self.name,
            )

        # Resolve whole-URI package variables (lazy: no loader call without any)
        try:
            resolved_vars = self._resolve_package_variable_uris(
                context.package_variables, context.environment
            )
        except _EnvSecretError as exc:
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=f"Cannot resolve package variable: {exc}",
                handler_name=self.name,
            )
        if resolved_vars is not context.package_variables:
            context = dataclasses.replace(context, package_variables=resolved_vars)

        # Check config-repo paths on the operator host, before any dispatch or rsync
        try:
            repo_vars = self._resolve_config_repo_paths(context.package_variables)
        except ValueError as exc:
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=str(exc),
                handler_name=self.name,
            )
        if repo_vars is not context.package_variables:
            context = dataclasses.replace(context, package_variables=repo_vars)

        # Fail before the script runs when a create_parent: false output has no parent dir
        parent_failure = self._check_output_parents(context, self._outputs_repo_root())
        if parent_failure is not None:
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=parent_failure,
                handler_name=self.name,
            )

        # Prepare environment
        try:
            env = self._prepare_environment(context, env_dir)
        except _EnvSecretError as exc:
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=f"Cannot resolve handler env: {exc}",
                handler_name=self.name,
            )

        # Inject blueprint-specific env vars
        if blueprint_dir_str:
            env["INFRAFOUNDRY_BLUEPRINT_DIR"] = blueprint_dir_str

        # Inject package dir so blueprint scripts can locate consumer-side
        # artifacts (e.g., generated inventory) without deriving them from
        # $(dirname "$0"), which resolves to the blueprint dir.
        package_dir = self.config.get("_package_dir")
        if package_dir:
            env["INFRAFOUNDRY_PACKAGE_DIR"] = str(package_dir)

        # Inject inventory path if a generated inventory exists
        if package_dir:
            inventory_path = Path(package_dir) / ".generated-inventory.yml"
            if inventory_path.exists():
                env["INFRAFOUNDRY_INVENTORY"] = str(inventory_path)

        # Dispatch: jumphost reexec if configured, else run locally.
        # The INFRAFOUNDRY_ON_JUMPHOST env guard prevents double-reexec if the
        # framework is ever invoked on the jumphost itself with that flag set.
        jumphost = str((context.package_variables or {}).get("jumphost", "")).strip()
        if jumphost and not os.environ.get("INFRAFOUNDRY_ON_JUMPHOST"):
            return self._execute_on_jumphost(script_path, env, context, jumphost)
        return self._execute_locally(script_path, working_dir, env, context)

    @staticmethod
    def _creates_parent(entry: dict[str, Any]) -> bool:
        """Return whether an output entry lets the framework create its dest parent."""
        return entry.get("create_parent", True) is not False

    @staticmethod
    def _missing_parent_message(dest: Path) -> str:
        """Return the failure message for a ``create_parent: false`` dest without a parent."""
        return (
            f"output dest {dest}: parent directory {dest.parent} does not exist "
            f"(create_parent: false; it is never created)"
        )

    def _render_output_dest(
        self,
        entry: dict[str, Any],
        template_env: jinja2.Environment,
        template_context: dict[str, Any],
        repo_root: Path | None,
    ) -> Path | None:
        """Render an output entry's ``dest`` to an operator-side path, silently.

        Args:
            entry: One ``outputs`` entry.
            template_env: Jinja2 environment.
            template_context: Package variables.
            repo_root: The resolved config repo root, or ``None``.

        Returns:
            The expanded destination, or ``None`` when it cannot be checked
            (render error, empty, relative without a repo root, or escaping the
            repo); copy-back reports those cases as warnings.
        """
        try:
            rendered = template_env.from_string(entry.get("dest", "")).render(**template_context)
            if not rendered.strip():
                return None
            if repo_root is not None:
                rendered = self._resolve_output_in_repo(rendered, repo_root)
        except (jinja2.TemplateError, ValueError):
            return None
        if not self._is_absolute_output_path(rendered):
            return None
        return Path(rendered).expanduser()

    def _check_output_parents(self, context: EventContext, repo_root: Path | None) -> str | None:
        """Check the parent of every ``create_parent: false`` output dest exists.

        Args:
            context: Event context; ``package_variables`` renders the dest.
            repo_root: The resolved config repo root, or ``None``.

        Returns:
            A failure message for the first missing parent, else ``None``.
        """
        outputs = [e for e in (self.config.get("outputs") or []) if not self._creates_parent(e)]
        if not outputs:
            return None
        template_env = create_jinja2_env(undefined=jinja2.Undefined)
        template_context = dict(context.package_variables or {})
        for entry in outputs:
            dest = self._render_output_dest(entry, template_env, template_context, repo_root)
            if dest is not None and not dest.parent.is_dir():
                return self._missing_parent_message(dest)
        return None

    def _outputs_repo_root(self) -> Path | None:
        """Return the repo root when relative outputs are enabled, else ``None``."""
        return self._repo_root() if self.config.get("config_repo_paths") else None

    def _repo_root(self) -> Path:
        """Return the resolved config repo root."""
        return self.config_base_dir.resolve()

    @staticmethod
    def _resolve_repo_path(raw: str, repo_root: Path) -> Path:
        """Resolve ``raw`` against the config repo root; ``~`` and absolute paths expand.

        Args:
            raw: Relative (to the repo root), absolute or ``~`` path.
            repo_root: The resolved config repo root.

        Returns:
            The resolved absolute path.

        Raises:
            ValueError: If the resolved path is not under ``repo_root``.
        """
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = repo_root / path
        resolved = path.resolve()
        if not resolved.is_relative_to(repo_root):
            raise ValueError(f"{raw!r} resolves to {resolved}, outside the config repo {repo_root}")
        return resolved

    def _resolve_config_repo_paths(self, package_variables: dict[str, Any]) -> dict[str, Any]:
        """Resolve the variables named in ``config_repo_paths`` to absolute repo paths.

        Args:
            package_variables: The event's package variables.

        Returns:
            ``package_variables`` itself when nothing changes, else a copy with
            each named non-empty variable replaced by its absolute path.

        Raises:
            ValueError: If a named variable's path lies outside the config repo.
        """
        names = self.config.get("config_repo_paths") or []
        if not names or not package_variables:
            return package_variables
        repo_root = self._repo_root()
        updated = dict(package_variables)
        for name in names:
            value = updated.get(name)
            if value is None or not str(value).strip():
                continue
            try:
                updated[name] = str(self._resolve_repo_path(str(value).strip(), repo_root))
            except ValueError as exc:
                raise ValueError(
                    f"{name} {exc}; it must be a path under this config repo "
                    f"(for example envs/<env>/...)"
                ) from exc
        return updated

    def _execute_locally(
        self,
        script_path: Path,
        working_dir: Path,
        env: dict[str, str],
        context: EventContext,
    ) -> EventResult:
        """Execute the script on the local host with real-time streaming.

        Args:
            script_path: Absolute path to the script to run
            working_dir: Working directory for the subprocess
            env: Environment variables for the subprocess
            context: Event context; forwarded to ``_process_outputs`` so
                declared ``outputs`` can be rendered against package
                variables on successful completion.

        Returns:
            EventResult with captured stdout/stderr and exit status
        """
        timeout = self.config.get("timeout", 300)
        start_time = time.monotonic()
        try:
            process = subprocess.Popen(  # operator-configured event script, list argv, no shell
                [str(script_path)],
                cwd=working_dir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )

            stdout_lines: list[str] = []
            stderr_lines: list[str] = []

            stdout_thread = threading.Thread(
                target=self._read_stream,
                args=(process.stdout, stdout_lines, ""),
                daemon=True,
            )
            stderr_thread = threading.Thread(
                target=self._read_stream,
                args=(process.stderr, stderr_lines, "red"),
                daemon=True,
            )
            stdout_thread.start()
            stderr_thread.start()

            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _terminate_process_group(process)
                stdout_thread.join(timeout=5)
                stderr_thread.join(timeout=5)
                duration = time.monotonic() - start_time
                return EventResult(
                    success=False,
                    abort=not self.config.get("continue_on_error", False),
                    reason=f"Timeout after {timeout} seconds",
                    stdout="\n".join(stdout_lines),
                    stderr="\n".join(stderr_lines),
                    duration_seconds=duration,
                    handler_name=self.name,
                )
            except BaseException:
                # The script left our foreground group (own session), so a
                # Ctrl-C would otherwise orphan its tree.
                _terminate_process_group(process)
                raise

            stdout_thread.join(timeout=5)
            stderr_thread.join(timeout=5)
            duration = time.monotonic() - start_time

            success = process.returncode == 0
            if success:
                outputs = self.config.get("outputs") or []
                if outputs:
                    output_errors = self._process_outputs(
                        outputs, context, repo_root=self._outputs_repo_root()
                    )
                    if output_errors:
                        return EventResult(
                            success=False,
                            abort=not self.config.get("continue_on_error", False),
                            reason="; ".join(output_errors),
                            stdout="\n".join(stdout_lines),
                            stderr="\n".join(stderr_lines),
                            duration_seconds=duration,
                            data={"returncode": process.returncode},
                            handler_name=self.name,
                        )
            return EventResult(
                success=success,
                abort=not success and not self.config.get("continue_on_error", False),
                reason=None if success else f"Exit code: {process.returncode}",
                stdout="\n".join(stdout_lines),
                stderr="\n".join(stderr_lines),
                duration_seconds=duration,
                data={"returncode": process.returncode},
                handler_name=self.name,
            )

        except PermissionError:
            return EventResult(
                success=False,
                reason=f"Permission denied: {script_path}",
                handler_name=self.name,
                duration_seconds=time.monotonic() - start_time,
            )

        except OSError as e:
            return EventResult(
                success=False,
                reason=f"OS error: {e}",
                handler_name=self.name,
                duration_seconds=time.monotonic() - start_time,
            )

    def _execute_on_jumphost(
        self,
        script_path: Path,
        env: dict[str, str],
        context: EventContext,
        jumphost: str,
    ) -> EventResult:
        """Execute the script on a remote jumphost via SSH.

        Rsyncs the script's parent directory (or, for a blueprint script, the
        whole blueprint directory) to a temp directory on the jumphost, then
        re-executes the script remotely with ``INFRAFOUNDRY_BLUEPRINT_DIR``
        pointing at the remote copy and ``INFRAFOUNDRY_PACKAGE_DIR`` at an
        empty per-run scratch directory. The package variables
        (minus ``jumphost``) are forwarded as JSON on stdin so secrets never
        appear on the command line or in remote ``ps`` output. The remote
        process sees ``INFRAFOUNDRY_ON_JUMPHOST=1`` so any blueprint-side shell
        helper that also implements reexec logic self-deactivates.

        Args:
            script_path: Absolute path to the script on the operator's host
            env: Environment variables used when invoking ssh locally
            context: Event context (source of ``package_variables``)
            jumphost: SSH destination (``user@host`` or host alias)

        Returns:
            EventResult with remote stdout/stderr and exit status
        """
        timeout = self.config.get("timeout", 300)
        script_dir = script_path.parent
        remote_dir = f"/tmp/infrafoundry-{uuid.uuid4().hex}"  # nosec B108  # remote path on the jumphost, uuid4 name, not a local temp file

        # Layout under remote_dir: blueprint/ (whole blueprint tree), src/
        # (script dir when the script is outside the blueprint), package/
        # (empty scratch dir), warnings.jsonl.
        blueprint_str = self.config.get("_blueprint_dir")
        blueprint_local = Path(blueprint_str) if blueprint_str else None
        script_rel: Path | None = None
        if blueprint_local is not None:
            try:
                script_rel = script_path.relative_to(blueprint_local)
            except ValueError:
                script_rel = None
        remote_blueprint = f"{remote_dir}/blueprint"
        # (local dir, remote path) pairs to rsync, in order.
        rsync_jobs: list[tuple[Path, str]] = []
        if blueprint_local is not None and script_rel is not None:
            rsync_jobs.append((blueprint_local, remote_blueprint))
            script_root, script_name = remote_blueprint, script_rel.as_posix()
        else:
            rsync_jobs.append((script_dir, f"{remote_dir}/src"))
            script_root, script_name = f"{remote_dir}/src", script_path.name
            if blueprint_local is not None:
                rsync_jobs.append((blueprint_local, remote_blueprint))

        remote_env: dict[str, str] = {k: env[k] for k in _JUMPHOST_CONTEXT_ENV if k in env}
        if blueprint_local is not None:
            remote_env["INFRAFOUNDRY_BLUEPRINT_DIR"] = remote_blueprint
        if self.config.get("_package_dir"):
            remote_env["INFRAFOUNDRY_PACKAGE_DIR"] = f"{remote_dir}/package"

        # Strip 'jumphost' from forwarded package variables so any remote
        # script that branches on ${jumphost:-} does not attempt another hop.
        remote_vars = dict(context.package_variables or {})
        remote_vars.pop("jumphost", None)
        remote_vars_json = json.dumps(remote_vars)

        ssh_opts = list(STRICT_HOST_KEY_ARGS)
        mkdir_cmd = [
            "ssh",
            *ssh_opts,
            jumphost,
            f"mkdir -p {remote_dir}/src {remote_dir}/package",
        ]
        # Warnings collection: if the orchestrator has set up a local
        # warnings file, point the remote wrapper at a file under
        # `remote_dir` so any JSONL records the remote script appends can
        # be scp'd back and folded into the local summary. If the local
        # env var is unset, skip the plumbing entirely so unrelated
        # callers don't pay for it.
        local_warnings_path = env.get("INFRAFOUNDRY_WARNINGS_FILE")
        remote_warnings_path = f"{remote_dir}/warnings.jsonl" if local_warnings_path else None

        # Parity with _execute_locally: re-export each scalar package variable
        # as INFRAFOUNDRY_VAR_<key> on the remote side so scripts using the
        # documented contract work under `set -u`. Object/array values are
        # only exposed via INFRAFOUNDRY_PACKAGE_VARS (JSON) since they can't
        # round-trip as shell scalars. Uses null-delimited output from python3
        # so values containing newlines, tabs, or equals signs are safe.
        # Requires python3 on the jumphost (checked by the wrapper itself).
        remote_pid_file = f"{remote_dir}/run.pid"
        remote_bash = _build_remote_bash(
            script_root,
            script_name,
            warnings_file=remote_warnings_path,
            env=remote_env,
            pid_file=remote_pid_file,
        )
        ssh_run_cmd = ["ssh", *ssh_opts, jumphost, remote_bash]
        cleanup_cmd = ["ssh", *ssh_opts, jumphost, f"rm -rf {remote_dir}"]

        start_time = time.monotonic()

        # Step 1: mkdir remote tmp dir
        try:
            mkdir_result = (
                subprocess.run(  # ssh/rsync/scp list argv to configured jumphost, no shell
                    mkdir_cmd,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=f"remote mkdir failed: {e}",
                duration_seconds=time.monotonic() - start_time,
                handler_name=self.name,
            )
        if mkdir_result.returncode != 0:
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=_with_host_key_hint(
                    f"remote mkdir failed: {mkdir_result.stderr.strip()}",
                    mkdir_result.stderr,
                    jumphost,
                ),
                stdout=mkdir_result.stdout,
                stderr=mkdir_result.stderr,
                duration_seconds=time.monotonic() - start_time,
                handler_name=self.name,
            )

        # Step 2: rsync the script directory (and blueprint tree) to jumphost
        for local_dir, remote_path in rsync_jobs:
            rsync_failure = self._rsync_to_remote(
                local_dir, jumphost, remote_path, cleanup_cmd, start_time
            )
            if rsync_failure is not None:
                return rsync_failure

        # Step 3: run the script remotely with streaming output.
        stdout_lines: list[str] = []
        stderr_lines: list[str] = []
        success = False
        output_errors: list[str] = []
        result: EventResult
        try:
            try:
                process = (
                    subprocess.Popen(  # ssh/rsync/scp list argv to configured jumphost, no shell
                        ssh_run_cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        env=env,
                    )
                )
            except OSError as e:
                return EventResult(
                    success=False,
                    abort=not self.config.get("continue_on_error", False),
                    reason=f"failed to launch remote ssh: {e}",
                    duration_seconds=time.monotonic() - start_time,
                    handler_name=self.name,
                )

            # Forward package vars JSON via stdin, then close it so the
            # remote $(cat) returns.
            if process.stdin is not None:
                try:
                    process.stdin.write(remote_vars_json)
                    process.stdin.close()
                except BrokenPipeError:
                    pass

            stdout_thread = threading.Thread(
                target=self._read_stream,
                args=(process.stdout, stdout_lines, ""),
                daemon=True,
            )
            stderr_thread = threading.Thread(
                target=self._read_stream,
                args=(process.stderr, stderr_lines, "red"),
                daemon=True,
            )
            stdout_thread.start()
            stderr_thread.start()

            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                self._kill_remote_process_group(jumphost, ssh_opts, remote_pid_file)
                stdout_thread.join(timeout=5)
                stderr_thread.join(timeout=5)
                duration = time.monotonic() - start_time
                return EventResult(
                    success=False,
                    abort=not self.config.get("continue_on_error", False),
                    reason=f"Timeout after {timeout} seconds",
                    stdout="\n".join(stdout_lines),
                    stderr="\n".join(stderr_lines),
                    duration_seconds=duration,
                    handler_name=self.name,
                )
            except BaseException:
                process.kill()
                self._kill_remote_process_group(jumphost, ssh_opts, remote_pid_file)
                raise

            stdout_thread.join(timeout=5)
            stderr_thread.join(timeout=5)
            duration = time.monotonic() - start_time

            success = process.returncode == 0
            result = EventResult(
                success=success,
                abort=not success and not self.config.get("continue_on_error", False),
                reason=None if success else f"Exit code: {process.returncode}",
                stdout="\n".join(stdout_lines),
                stderr="\n".join(stderr_lines),
                duration_seconds=duration,
                data={"returncode": process.returncode},
                handler_name=self.name,
            )
        finally:
            # Pull any warnings emitted by the remote script back onto the
            # operator's host and append them to the local warnings file.
            # Best-effort: scp/read failures are non-fatal — we still
            # clean up the remote dir below.
            if local_warnings_path and remote_warnings_path:
                self._fetch_remote_warnings(
                    jumphost,
                    ssh_opts,
                    remote_warnings_path,
                    Path(local_warnings_path),
                )
            # Pull declared outputs back from the jumphost. Gated on
            # ``success`` so failed runs don't ship partial artifacts; run
            # before cleanup so the remote tmp dir still exists. All scp
            # failures are non-fatal and surface as warnings.
            if success:
                outputs = self.config.get("outputs") or []
                if outputs:
                    output_errors = self._process_outputs(
                        outputs,
                        context,
                        jumphost=jumphost,
                        ssh_opts=ssh_opts,
                        repo_root=self._outputs_repo_root(),
                    )
            self._cleanup_remote(cleanup_cmd)
        if output_errors:
            return dataclasses.replace(
                result,
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason="; ".join(output_errors),
            )
        return result

    def _rsync_to_remote(
        self,
        local_dir: Path,
        jumphost: str,
        remote_path: str,
        cleanup_cmd: list[str],
        start_time: float,
    ) -> EventResult | None:
        """Rsync ``local_dir/`` to ``remote_path/`` on the jumphost.

        On failure the remote temp dir is cleaned up.

        Args:
            local_dir: Local directory whose contents are copied
            jumphost: SSH destination
            remote_path: Absolute remote destination directory
            cleanup_cmd: ssh+rm-rf command to run on failure
            start_time: ``time.monotonic()`` of the run, for the duration

        Returns:
            A failure ``EventResult``, or ``None`` on success.
        """
        rsync_cmd = [
            "rsync",
            "-a",
            "-e",
            f"ssh {STRICT_HOST_KEY_OPTS}",
            f"{local_dir}/",
            f"{jumphost}:{remote_path}/",
        ]
        try:
            rsync_result = (
                subprocess.run(  # ssh/rsync/scp list argv to configured jumphost, no shell
                    rsync_cmd,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            self._cleanup_remote(cleanup_cmd)
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=f"rsync setup failed: {e}",
                duration_seconds=time.monotonic() - start_time,
                handler_name=self.name,
            )
        if rsync_result.returncode != 0:
            self._cleanup_remote(cleanup_cmd)
            return EventResult(
                success=False,
                abort=not self.config.get("continue_on_error", False),
                reason=_with_host_key_hint(
                    f"rsync setup failed: {rsync_result.stderr.strip()}",
                    rsync_result.stderr,
                    jumphost,
                ),
                stdout=rsync_result.stdout,
                stderr=rsync_result.stderr,
                duration_seconds=time.monotonic() - start_time,
                handler_name=self.name,
            )
        return None

    def _kill_remote_process_group(self, jumphost: str, ssh_opts: list[str], pid_file: str) -> None:
        """Signal the remote script's process group, swallowing all errors.

        Reads the wrapper shell's pid from ``pid_file`` and sends SIGTERM to
        its process group, then SIGKILL after 10 seconds. Processes that
        started their own session are not reached.

        Args:
            jumphost: SSH destination
            ssh_opts: Extra ssh options
            pid_file: Remote path holding the wrapper shell's pid
        """
        quoted = shlex.quote(pid_file)
        remote_cmd = (
            f"p=$(cat {quoted} 2>/dev/null) || exit 0; "
            '[ -n "$p" ] || exit 0; '
            'kill -TERM -- -"$p" 2>/dev/null || kill -TERM "$p" 2>/dev/null; '
            "sleep 10; "
            'kill -KILL -- -"$p" 2>/dev/null; '
            "exit 0"
        )
        try:
            result = subprocess.run(  # ssh/rsync/scp list argv to configured jumphost, no shell
                ["ssh", *ssh_opts, jumphost, remote_cmd],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != 0:
                logger.warning(
                    "Remote process group kill failed (ignored): exit %s", result.returncode
                )
        except (OSError, subprocess.TimeoutExpired) as e:
            logger.warning("Remote process group kill failed (ignored): %s", e)

    def _cleanup_remote(self, cleanup_cmd: list[str]) -> None:
        """Run the remote tmp dir cleanup, swallowing all errors.

        Args:
            cleanup_cmd: The full ssh+rm-rf command list to run
        """
        try:
            result = subprocess.run(  # ssh/rsync/scp list argv to configured jumphost, no shell
                cleanup_cmd,
                capture_output=True,
                timeout=30,
            )
            if result.returncode != 0:
                logger.warning(
                    "Remote cleanup failed (ignored): %s",
                    result.stderr.decode(errors="replace").strip()
                    if result.stderr
                    else f"exit {result.returncode}",
                )
        except (OSError, subprocess.TimeoutExpired) as e:
            logger.warning("Remote cleanup failed (ignored): %s", e)

    def _fetch_remote_warnings(
        self,
        jumphost: str,
        ssh_opts: list[str],
        remote_warnings_path: str,
        local_warnings_path: Path,
    ) -> None:
        """Copy the remote warnings file back and append it to the local one.

        Uses ``scp`` (rather than ``ssh cat``) so stderr from the remote
        shell cannot mix into the data stream. Failure — missing file,
        empty file, ssh error — is non-fatal: the warnings collector is
        supplemental and must not break an otherwise-successful apply.

        Args:
            jumphost: SSH destination.
            ssh_opts: Shared ssh options (e.g. ``-o StrictHostKeyChecking=yes``).
            remote_warnings_path: Absolute path on the jumphost.
            local_warnings_path: The orchestrator's local warnings file to
                append the remote content to.
        """
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".jsonl",
            prefix="infrafoundry-remote-warnings-",
            delete=False,
        ) as staging:
            staging_path = Path(staging.name)
        try:
            scp_cmd = [
                "scp",
                *ssh_opts,
                f"{jumphost}:{remote_warnings_path}",
                str(staging_path),
            ]
            try:
                result = subprocess.run(  # ssh/rsync/scp list argv to configured jumphost, no shell
                    scp_cmd,
                    capture_output=True,
                    timeout=60,
                )
            except (OSError, subprocess.TimeoutExpired) as e:
                logger.debug("scp of remote warnings file failed (ignored): %s", e)
                return
            if result.returncode != 0:
                logger.debug(
                    "scp of remote warnings file returned %d (ignored): %s",
                    result.returncode,
                    result.stderr.decode(errors="replace").strip() if result.stderr else "",
                )
                return
            try:
                remote_content = staging_path.read_bytes()
            except OSError as e:
                logger.debug("reading staged remote warnings failed (ignored): %s", e)
                return
            if not remote_content:
                return
            try:
                with open(local_warnings_path, "ab") as fh:
                    # Hold the lock for the duration of the append so we
                    # don't interleave with any other thread/process
                    # appending to the same file via emit_warning().
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                    try:
                        fh.write(remote_content)
                        if not remote_content.endswith(b"\n"):
                            fh.write(b"\n")
                        fh.flush()
                    finally:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError as e:
                logger.debug("appending remote warnings locally failed (ignored): %s", e)
        finally:
            try:
                staging_path.unlink(missing_ok=True)
            except OSError as e:
                logger.debug("removing staged remote warnings failed (ignored): %s", e)

    def _process_outputs(
        self,
        outputs: list[dict[str, Any]],
        context: EventContext,
        *,
        jumphost: str | None = None,
        ssh_opts: list[str] | None = None,
        repo_root: Path | None = None,
    ) -> list[str]:
        """Copy declared script outputs back to the operator's workstation.

        Runs after a script handler reports success. Each entry's ``source``
        and ``dest`` are Jinja2-rendered against the package variables, both
        must resolve to absolute paths, and the destination's parent
        directory is created before the copy (unless the entry sets
        ``create_parent: false``). When ``jumphost`` is provided
        the transport is ``scp`` (one invocation per entry); otherwise the
        copy is local (``shutil.copy2``). All failure modes — template
        errors, non-absolute paths, missing sources, scp non-zero, permission
        issues — are non-fatal, except a missing parent of a
        ``create_parent: false`` dest: they emit a warning via
        :func:`infrafoundry.core.warnings.emit_warning` and the loop
        continues to the next entry. An entry whose ``source`` and ``dest``
        both render empty (an optional output whose variable is unset) is
        skipped silently, without a warning.

        Args:
            outputs: The validated (possibly empty) ``outputs`` list from the
                handler config.
            context: The event context; ``package_variables`` is used as the
                Jinja2 template context.
            jumphost: SSH destination when the script ran on a jumphost.
                ``None`` for local execution.
            ssh_opts: Shared ssh options (e.g.
                ``["-o", "StrictHostKeyChecking=yes"]``). Only used when
                ``jumphost`` is set.
            repo_root: The resolved config repo root when the handler declares
                ``config_repo_paths``. A relative ``source``/``dest`` is then
                resolved against it (and must stay under it); otherwise
                relative paths are skipped with a warning.

        Returns:
            Fatal error messages, one per ``create_parent: false`` entry whose
            destination parent is missing (nothing is copied for it). Empty
            when every entry was handled or only warned.
        """
        errors: list[str] = []
        if not outputs:
            return errors

        template_env = create_jinja2_env(undefined=jinja2.Undefined)
        template_context = dict(context.package_variables or {})

        for entry in outputs:
            raw_source = entry.get("source", "")
            raw_dest = entry.get("dest", "")
            try:
                rendered_source = template_env.from_string(raw_source).render(**template_context)
                rendered_dest = template_env.from_string(raw_dest).render(**template_context)
            except jinja2.TemplateError as exc:
                message = (
                    f"failed to render output template "
                    f"(source={raw_source!r}, dest={raw_dest!r}): {exc}"
                )
                logger.debug(message)
                emit_warning("script_handler_outputs", message)
                continue

            # An optional output whose variable is unset renders empty: nothing to copy.
            if not rendered_source.strip() and not rendered_dest.strip():
                logger.debug("skipping output entry: source and dest both render empty")
                continue

            if repo_root is not None:
                try:
                    rendered_source = self._resolve_output_in_repo(rendered_source, repo_root)
                    rendered_dest = self._resolve_output_in_repo(rendered_dest, repo_root)
                except ValueError as exc:
                    message = f"output skipped: {exc}"
                    logger.debug(message)
                    emit_warning("script_handler_outputs", message)
                    continue

            if not self._is_absolute_output_path(rendered_source):
                message = f"output source must be an absolute path (got {rendered_source!r})"
                logger.debug(message)
                emit_warning("script_handler_outputs", message)
                continue
            if not self._is_absolute_output_path(rendered_dest):
                message = f"output dest must be an absolute path (got {rendered_dest!r})"
                logger.debug(message)
                emit_warning("script_handler_outputs", message)
                continue

            # Expand ~ on the operator-side dest only. ``source`` is either
            # local (also operator-side, where expanding ~ is also fine) or
            # on the jumphost, in which case ``scp`` will expand ~ against
            # the remote user's home for us.
            local_dest = Path(rendered_dest).expanduser()
            if not self._creates_parent(entry):
                if not local_dest.parent.is_dir():
                    message = self._missing_parent_message(local_dest)
                    logger.debug(message)
                    errors.append(message)
                    continue
            else:
                try:
                    local_dest.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    message = f"failed to create parent directory for {local_dest}: {exc}"
                    logger.debug(message)
                    emit_warning("script_handler_outputs", message)
                    continue

            if jumphost is None:
                self._process_output_local(rendered_source, local_dest)
            else:
                self._process_output_remote(
                    jumphost,
                    ssh_opts or [],
                    rendered_source,
                    local_dest,
                )
        return errors

    def _resolve_output_in_repo(self, value: str, repo_root: Path) -> str:
        """Resolve a relative output path against the repo root; leave other values alone.

        Args:
            value: Rendered ``source`` or ``dest``.
            repo_root: The resolved config repo root.

        Returns:
            The absolute path as a string for a relative value, else ``value``.

        Raises:
            ValueError: If a relative value resolves outside the repo.
        """
        if not value.strip() or self._is_absolute_output_path(value):
            return value
        return str(self._resolve_repo_path(value, repo_root))

    @staticmethod
    def _is_absolute_output_path(value: str) -> bool:
        """Return True if ``value`` looks like an absolute path for outputs.

        Absolute paths start with ``/``; ``~``-prefixed paths (``~`` alone,
        ``~/...``) are also accepted because they're resolvable either by
        :py:meth:`pathlib.Path.expanduser` on the operator side or by the
        remote shell when handed to ``scp``.
        """
        return value.startswith("/") or value.startswith("~")

    def _process_output_local(self, source: str, dest: Path) -> None:
        """Copy a single declared output between two local paths.

        Args:
            source: Rendered source path (absolute; ``~`` accepted).
            dest: Rendered destination path, already ``expanduser``'d.
        """
        source_path = Path(source).expanduser()
        if source_path == dest:
            logger.debug("output source == dest (%s); skipping local copy", dest)
            return
        if not source_path.exists():
            message = f"output source not found: {source_path}"
            logger.debug(message)
            emit_warning("script_handler_outputs", message)
            return
        try:
            shutil.copy2(source_path, dest)
        except OSError as exc:
            message = f"failed to copy {source_path} -> {dest}: {exc}"
            logger.debug(message)
            emit_warning("script_handler_outputs", message)

    def _process_output_remote(
        self,
        jumphost: str,
        ssh_opts: list[str],
        source: str,
        dest: Path,
    ) -> None:
        """Fetch a single declared output from the jumphost via ``scp``.

        Args:
            jumphost: SSH destination (``user@host`` or alias).
            ssh_opts: Shared ssh options reused from the parent handler.
            source: Absolute path on the jumphost. May contain ``~``, which
                the remote shell expands.
            dest: Destination path on the operator's workstation, already
                ``expanduser``'d and with its parent created.
        """
        scp_cmd = [
            "scp",
            *ssh_opts,
            f"{jumphost}:{source}",
            str(dest),
        ]
        try:
            result = subprocess.run(  # ssh/rsync/scp list argv to configured jumphost, no shell
                scp_cmd,
                capture_output=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            message = f"scp of output {source} -> {dest} failed: {exc}"
            logger.debug(message)
            emit_warning("script_handler_outputs", message)
            return
        if result.returncode != 0:
            stderr_text = result.stderr.decode(errors="replace").strip() if result.stderr else ""
            message = (
                f"scp of output {source} -> {dest} returned {result.returncode}: {stderr_text}"
            )
            logger.debug(message)
            emit_warning("script_handler_outputs", message)

    def _read_stream(
        self,
        stream: IO[str] | None,
        collected: list[str],
        style: str = "",
    ) -> None:
        """Read a stream line-by-line, optionally printing to console.

        Args:
            stream: The stdout or stderr pipe to read
            collected: List to append lines to for later capture
            style: Rich style name for console output (e.g. "red" for stderr)
        """
        if stream is None:
            return
        for line in stream:
            stripped = line.rstrip("\n")
            collected.append(stripped)
            if self.console is not None:
                if style:
                    self.console.print(f"    [{style}]{stripped}[/{style}]")
                else:
                    self.console.print(f"    {stripped}")

    def _prepare_environment(
        self,
        context: EventContext,
        working_dir: Path,
    ) -> dict[str, str]:
        """Prepare environment variables for script execution.

        Args:
            context: Event context
            working_dir: Working directory for script

        Returns:
            Environment variable dictionary
        """
        # Start with current environment
        env = os.environ.copy()

        # Add InfraFoundry-specific variables
        env["INFRAFOUNDRY_ENV"] = context.environment
        env["INFRAFOUNDRY_CONFIG_DIR"] = str(working_dir)
        env["INFRAFOUNDRY_EVENT"] = context.event_type.value

        if context.provider:
            env["INFRAFOUNDRY_PROVIDER"] = context.provider

        if context.resource:
            env["INFRAFOUNDRY_RESOURCE"] = context.resource

        if context.runner:
            env["INFRAFOUNDRY_RUNNER"] = context.runner

        if phase := context.data.get("phase"):
            env["INFRAFOUNDRY_PHASE"] = str(phase)

        if context.deployment_id:
            env["INFRAFOUNDRY_DEPLOYMENT_ID"] = str(context.deployment_id)

        if context.target_resources:
            env["INFRAFOUNDRY_TARGET_RESOURCES"] = ",".join(context.target_resources)

        # Add package variables as JSON and individual env vars
        if context.package_variables:
            env["INFRAFOUNDRY_PACKAGE_VARS"] = json.dumps(context.package_variables)
            for key, value in context.package_variables.items():
                env[f"INFRAFOUNDRY_VAR_{key}"] = str(value)

        # Add custom environment variables from config
        custom_env = self.config.get("env", {})
        uri_values = self._resolve_secret_uris(custom_env, context.environment)
        template_values = self._resolve_secret_templates(custom_env, context.environment)
        for key, value in custom_env.items():
            if key in uri_values:
                env[key] = uri_values[key]
                continue
            if key in template_values:
                env[key] = template_values[key]
                continue
            env[key] = self._resolve_secrets(value, context.environment)

        return env

    def _resolve_secret_uris(self, custom_env: Mapping[str, Any], env_name: str) -> dict[str, str]:
        """Resolve the ``env`` values that are whole ``secret://`` URIs.

        The resolved values are returned for the subprocess environment only; nothing here
        logs them, and every error message names the key and URI, never a value.

        Args:
            custom_env: The handler's ``env`` block
            env_name: Environment name for the config lookup

        Returns:
            Map of env key to resolved value, for the URI values only

        Raises:
            _EnvSecretError: If a URI cannot be resolved
        """
        uris = {k: v for k, v in custom_env.items() if isinstance(v, str) and is_secret_uri(v)}
        return self._lookup_secret_uris(uris, env_name, "env")

    def _resolve_package_variable_uris(
        self, variables: dict[str, Any], env_name: str
    ) -> dict[str, Any]:
        """Resolve the package variables that are whole ``secret://`` URIs.

        Only top-level string values that are wholly a URI are resolved; embedded URIs and
        URIs nested in lists or dicts are left alone. Nothing here logs a resolved value.

        Args:
            variables: The package variables of the event context
            env_name: Environment name for the config lookup

        Returns:
            The same mapping object when it holds no URI values, else a copy with the URI
            values replaced by their resolved values

        Raises:
            _EnvSecretError: If a URI cannot be resolved
        """
        uris = {k: v for k, v in variables.items() if isinstance(v, str) and is_secret_uri(v)}
        if not uris:
            return variables
        resolved = self._lookup_secret_uris(uris, env_name, "package variable")
        return {**variables, **resolved}

    def _lookup_secret_uris(
        self, uris: Mapping[str, str], env_name: str, label: str
    ) -> dict[str, str]:
        """Look up whole ``secret://`` URIs through the environment's secret backends.

        Args:
            uris: Map of name to URI
            env_name: Environment name for the config lookup
            label: Prefix naming what the key is in errors (``env`` or ``package variable``)

        Returns:
            Map of name to resolved value

        Raises:
            _EnvSecretError: If a URI cannot be resolved; the message never has a value
        """
        return lookup_secret_uris(self.env_config_loader, uris, env_name, label)

    def _resolve_secret_templates(
        self, custom_env: Mapping[str, Any], env_name: str
    ) -> dict[str, str]:
        """Resolve ``{{ secrets.<path> }}`` templates against the environment's secrets.

        Used when no ``secret_resolver`` is set (the production case). ``<path>`` is a dotted
        path into the environment's decrypted ``secrets.yaml``. Every error names the env key
        and the template, never a value.

        Args:
            custom_env: The handler's ``env`` block
            env_name: Environment name for the config lookup

        Returns:
            Map of env key to resolved value, for the templated values only

        Raises:
            _EnvSecretError: If the environment cannot be loaded or a path is missing
        """
        if self.secret_resolver is not None:
            return {}
        templated = {
            k: v
            for k, v in custom_env.items()
            if isinstance(v, str) and not is_secret_uri(v) and self.SECRET_PATTERN.search(v)
        }
        if not templated:
            return {}

        from infrafoundry.secrets.environment import SecretRefLookup

        first_key, first_value = next(iter(templated.items()))
        first_ref = self.SECRET_PATTERN.search(first_value)
        first_label = first_ref.group(0) if first_ref else "{{ secrets... }}"
        if self.env_config_loader is None:
            raise _EnvSecretError(
                f"env '{first_key}': '{first_label}': "
                "no environment loader to resolve secrets templates"
            )
        try:
            env_config = self.env_config_loader(env_name)
        except Exception as exc:
            raise _EnvSecretError(
                f"env '{first_key}': '{first_label}': "
                f"cannot load environment '{env_name}' ({type(exc).__name__})"
            ) from None

        resolved: dict[str, str] = {}
        with SecretRefLookup(env_config) as lookup:
            for key, value in templated.items():

                def replace(match: re.Match[str], key: str = key) -> str:
                    path = match.group(1)
                    try:
                        return lookup.lookup(path)
                    except KeyError:
                        raise _EnvSecretError(
                            f"env '{key}': '{match.group(0)}': secret path '{path}' is not "
                            f"present in env '{env_name}' secrets"
                        ) from None

                resolved[key] = self.SECRET_PATTERN.sub(replace, value)
        return resolved

    def _resolve_secrets(self, value: str, env_name: str) -> str:
        """Resolve {{ secrets.xxx }} templates through a supplied ``secret_resolver``.

        Without a ``secret_resolver`` the value is returned unchanged; templates are then
        resolved by :meth:`_resolve_secret_templates` before this runs.

        Args:
            value: String that may contain secret templates
            env_name: Environment name for secret lookup

        Returns:
            Value with secrets resolved

        Raises:
            _EnvSecretError: If the resolver fails for a path
        """
        resolver = self.secret_resolver
        if "{{" not in value or resolver is None:
            return value

        def replace_secret(match: re.Match[str]) -> str:
            secret_path = match.group(1)
            try:
                return str(resolver(env_name, secret_path))
            except Exception:
                raise _EnvSecretError(
                    f"'{match.group(0)}': cannot resolve secret path '{secret_path}'"
                ) from None

        return self.SECRET_PATTERN.sub(replace_secret, value)
