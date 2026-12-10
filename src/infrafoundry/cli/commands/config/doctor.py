"""Config doctor command - Check configuration repository health."""

from __future__ import annotations

import os
from pathlib import Path

import click

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.deprecated_secret_uris import find_deprecated_secret_uris
from infrafoundry.core.config.deprecated_settings import find_deprecated_notifications
from infrafoundry.core.config_env import ConfigEnvResult
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.core.requirements.manager import RequirementsManager
from infrafoundry.core.state.urls import display_url

from ...utils import console as cli_console
from ...utils import raise_cli_error
from ..doctor_utils import (
    CheckResult,
    render_check_results_json,
    render_check_results_text,
)
from .envs import _get_state_db_environments


def _check_config_repo(config_dir: Path | None) -> CheckResult:
    """Check if configuration repository is set and valid.

    Args:
        config_dir: Path to the config repository, or ``None``.

    Returns:
        A ``CheckResult`` describing the config repo status.
    """
    if config_dir:
        if config_dir.exists():
            envs_dir = config_dir / "envs"
            if envs_dir.exists():
                return CheckResult(
                    name="Config Repository",
                    status="ok",
                    message=str(config_dir),
                )
            return CheckResult(
                name="Config Repository",
                status="warning",
                message=f"{config_dir} exists but missing envs/ directory",
                suggestion="Create envs/ directory with environment configurations",
            )
        return CheckResult(
            name="Config Repository",
            status="error",
            message=f"{config_dir} does not exist",
            suggestion="Check the path or create the directory",
        )

    env_value = os.getenv("INFRAFOUNDRY_CONFIG_REPO")
    if env_value:
        return _check_config_repo(Path(env_value))

    return CheckResult(
        name="Config Repository",
        status="warning",
        message="Not configured",
        suggestion="Set INFRAFOUNDRY_CONFIG_REPO or use --config-dir",
    )


def _check_environments(config_dir: Path | None) -> CheckResult:
    """Check available environments.

    Args:
        config_dir: Path to the config repository, or ``None``.

    Returns:
        A ``CheckResult`` describing environment availability.
    """
    try:
        if config_dir:
            config_manager = ConfigManager(base_dir=config_dir / "envs")
        elif config_repo := os.getenv("INFRAFOUNDRY_CONFIG_REPO"):
            config_manager = ConfigManager(base_dir=Path(config_repo) / "envs")
        else:
            return CheckResult(
                name="Environments",
                status="warning",
                message="Cannot check - config repo not set",
                suggestion="Configure INFRAFOUNDRY_CONFIG_REPO first",
            )

        environments = config_manager.list_environments()
        if environments:
            return CheckResult(
                name="Environments",
                status="ok",
                message=f"{len(environments)} found: {', '.join(environments)}",
            )
        return CheckResult(
            name="Environments",
            status="warning",
            message="No environments found",
            suggestion="Create environment directories in envs/",
        )
    except Exception as e:
        return CheckResult(
            name="Environments",
            status="error",
            message=f"Error: {e}",
            suggestion="Check configuration directory structure",
        )


def _check_requirements(config_dir: Path | None) -> list[CheckResult]:
    """Check each environment's blueprint requirements (#1046).

    Args:
        config_dir: Path to the config repository, or ``None``.

    Returns:
        One ``CheckResult`` per environment, or a single warning when the
        config repo is not set.
    """
    if config_dir:
        config_manager = ConfigManager(base_dir=config_dir / "envs")
    elif config_repo := os.getenv("INFRAFOUNDRY_CONFIG_REPO"):
        config_manager = ConfigManager(base_dir=Path(config_repo) / "envs")
    else:
        return [
            CheckResult(
                name="Requirements",
                status="warning",
                message="Cannot check - config repo not set",
                suggestion="Configure INFRAFOUNDRY_CONFIG_REPO first",
            )
        ]

    manager = RequirementsManager(config_manager)
    results: list[CheckResult] = []
    for env_name in config_manager.list_environments():
        name = f"Requirements ({env_name})"
        try:
            report = manager.check(env_name)
        except Exception as e:
            results.append(
                CheckResult(
                    name=name,
                    status="error",
                    message=f"Error: {e}",
                    suggestion="Fix the blueprint's requirements: block",
                )
            )
            continue
        if not report.statuses:
            results.append(CheckResult(name=name, status="ok", message="No blueprint requirements"))
        elif report.unmet:
            unmet = ", ".join(f"{s.name}{s.wanted} ({s.problem})" for s in report.unmet)
            results.append(
                CheckResult(
                    name=name,
                    status="error",
                    message=f"{len(report.unmet)} of {len(report.statuses)} unmet: {unmet}",
                    suggestion="; ".join(dict.fromkeys(s.fix for s in report.unmet)),
                )
            )
        else:
            results.append(
                CheckResult(
                    name=name,
                    status="ok",
                    message=f"{len(report.statuses)} met",
                )
            )
    return results


def _check_deprecated_secret_uris(config_dir: Path | None) -> list[CheckResult]:
    """Warn about files that still use ``secret://env_secrets/`` instead of ``secret://sops/``.

    Reports the relative file path and the count only, never a value.

    Args:
        config_dir: Path to the config repository, or ``None``.

    Returns:
        One warning per affected file; empty when there is none or no config repo.
    """
    if config_dir:
        root = config_dir
    elif config_repo := os.getenv("INFRAFOUNDRY_CONFIG_REPO"):
        root = Path(config_repo)
    else:
        return []
    return [
        CheckResult(
            name=f"Deprecated secret URI ({rel})",
            status="warning",
            message=f"{count} 'secret://env_secrets/' reference(s)",
            suggestion="Rename them to 'secret://sops/'; env_secrets is a deprecated alias",
        )
        for rel, count in find_deprecated_secret_uris(root)
    ]


def _check_deprecated_notifications(config_dir: Path | None) -> list[CheckResult]:
    """Warn about environments whose settings.yaml still has a ``notifications:`` block.

    Args:
        config_dir: Path to the config repository, or ``None``.

    Returns:
        One warning per affected file; empty when there is none or no config repo.
    """
    if config_dir:
        root = config_dir
    elif config_repo := os.getenv("INFRAFOUNDRY_CONFIG_REPO"):
        root = Path(config_repo)
    else:
        return []
    return [
        CheckResult(
            name=f"Deprecated notifications block ({rel})",
            status="warning",
            message="the 'notifications' block is ignored",
            suggestion=(
                "Move the channels to health.notify with an events: list; "
                "see docs/configuration/notifications.md"
            ),
        )
        for rel in find_deprecated_notifications(root)
    ]


def _check_state_backend() -> CheckResult:
    """Check state backend configuration.

    Returns:
        A ``CheckResult`` describing state backend status.
    """
    from infrafoundry.core.state.state_manager import StateManager

    try:
        StateManager()
        return CheckResult(
            name="State Backend",
            status="ok",
            message="SQLite backend initialized",
        )
    except Exception as e:
        return CheckResult(
            name="State Backend",
            status="warning",
            message=f"Not initialized: {e}",
            suggestion="Run 'infra state init' to initialize state backend",
        )


def _check_config_env(config_env: ConfigEnvResult | None) -> CheckResult | None:
    """Report what the config repository's ``infrafoundry.env`` contributed.

    Args:
        config_env: Result of loading the file at startup, or ``None`` when no repo is set.

    Returns:
        A ``CheckResult``, or ``None`` when the file does not exist.
    """
    if config_env is None or not config_env.exists:
        return None
    name = "Config Environment File"
    if config_env.error:
        return CheckResult(
            name=name,
            status="warning",
            message=f"Cannot read {config_env.path.name}: {config_env.error}",
        )

    problems: list[str] = []
    if config_env.unknown:
        problems.append(f"ignored non-InfraFoundry keys: {', '.join(sorted(config_env.unknown))}")
    state_file = config_env.file_values.get("INFRAFOUNDRY_STATE_CONNECTION")
    state_active = os.environ.get("INFRAFOUNDRY_STATE_CONNECTION")
    if state_file and state_file != state_active:
        active = display_url(state_active) if state_active else "default local SQLite"
        problems.append(
            f"state database is {active} but {config_env.path.name} names {display_url(state_file)}"
        )

    applied = ", ".join(sorted(config_env.applied)) or "none"
    message = f"Applied from {config_env.path.name}: {applied}"
    if config_env.already_set:
        message += f"; already set in environment: {', '.join(sorted(config_env.already_set))}"
    if problems:
        return CheckResult(
            name=name,
            status="warning",
            message=f"{message}; {'; '.join(problems)}",
            suggestion="Unset the conflicting environment variable or fix the file",
        )
    return CheckResult(name=name, status="ok", message=message)


def _check_sops_keys(config_age_key: Path | None = None) -> CheckResult:
    """Check if SOPS/age keys are configured and report which source supplies the key.

    Args:
        config_age_key: The config repository key foundry applied at startup, if any.

    Returns:
        A ``CheckResult`` describing SOPS key availability and its source.
    """
    name = "SOPS/Age Keys"
    env_value = os.getenv("SOPS_AGE_KEY_FILE")
    if env_value:
        key_path = Path(env_value)
        if not key_path.is_file():
            return CheckResult(
                name=name,
                status="warning",
                message=f"{key_path} does not exist",
                suggestion="Point SOPS_AGE_KEY_FILE at an existing age key file",
            )
        source = (
            "config repo default"
            if config_age_key is not None and key_path == config_age_key
            else "SOPS_AGE_KEY_FILE"
        )
        return CheckResult(name=name, status="ok", message=f"{key_path} ({source})")

    default_key = Path.home() / ".config" / "sops" / "age" / "keys.txt"
    if default_key.exists():
        return CheckResult(name=name, status="ok", message=f"{default_key} (SOPS default)")

    return CheckResult(
        name=name,
        status="warning",
        message="Not found",
        suggestion=(
            "Run 'age-keygen', save the key as the config repository's secrets/age.key "
            "or set SOPS_AGE_KEY_FILE"
        ),
    )


def _check_consistency(config_dir: Path | None, deep: bool) -> CheckResult:
    """Check state/filesystem environment consistency.

    Args:
        config_dir: Path to the config repository, or ``None``.
        deep: Whether to include per-env resource counts.

    Returns:
        A ``CheckResult`` describing consistency status.
    """
    try:
        if config_dir:
            config_manager = ConfigManager(base_dir=config_dir / "envs")
        else:
            config_manager = ConfigManager()
        fs_envs = set(config_manager.list_environments())
    except Exception as e:
        return CheckResult(
            name="State Consistency",
            status="error",
            message=f"Cannot read filesystem environments: {e}",
            suggestion="Check configuration directory structure",
        )

    db_env_list, resource_counts, db_available = _get_state_db_environments()
    if not db_available:
        return CheckResult(
            name="State Consistency",
            status="warning",
            message="State database unavailable - cannot check consistency",
            suggestion="Initialize state backend first",
        )

    db_envs = set(db_env_list)
    fs_only = fs_envs - db_envs
    db_only = db_envs - fs_envs

    if fs_only or db_only:
        parts: list[str] = ["Mismatch found"]
        if fs_only:
            parts.append(f"filesystem-only: {', '.join(sorted(fs_only))}")
        if db_only:
            parts.append(f"state-db-only: {', '.join(sorted(db_only))}")
        message = "; ".join(parts)

        if deep and resource_counts:
            counts_msg = ", ".join(
                f"{env}: {resource_counts.get(env, 0)}" for env in sorted(db_envs)
            )
            message += f" (resource counts: {counts_msg})"

        return CheckResult(
            name="State Consistency",
            status="error",
            message=message,
            suggestion=(
                "Deploy missing environments, or remove stale state records with "
                + (
                    f"'foundry state prune --env {sorted(db_only)[0]}'"
                    if db_only
                    else "'foundry state prune --env <name>'"
                )
            ),
        )

    message = "All environments consistent"
    if deep and resource_counts:
        counts_msg = ", ".join(f"{env}: {resource_counts.get(env, 0)}" for env in sorted(db_envs))
        message += f" (resource counts: {counts_msg})"

    return CheckResult(
        name="State Consistency",
        status="ok",
        message=message,
    )


def _first_with_more(items: list[str]) -> str:
    """Return the first item, noting how many more follow."""
    if len(items) > 1:
        return f"{items[0]} (+{len(items) - 1} more)"
    return items[0]


def _check_blueprints() -> CheckResult:
    """Validate blueprint templates using static analysis.

    Returns:
        A ``CheckResult`` summarising blueprint health.
    """
    try:
        from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
        from infrafoundry.core.config.blueprint_validator import BlueprintValidator

        resolver = BlueprintResolver(base_dir=Path("."))
        names = resolver.list_blueprints()

        if not names:
            return CheckResult(
                name="Blueprints",
                status="ok",
                message="No blueprints found (nothing to validate)",
            )

        error_details: list[str] = []
        warning_details: list[str] = []

        for name in names:
            try:
                resolved = resolver.resolve(name)
                validator = BlueprintValidator(resolved)
                result = validator.validate()
                for prov in result.providers:
                    for err in prov.errors:
                        error_details.append(f"{name}/{prov.provider}: {err}")
                    for warn in prov.warnings:
                        warning_details.append(f"{name}/{prov.provider}: {warn}")
            except Exception as e:
                error_details.append(f"{name}: {e}")

        if error_details:
            message = (
                f"{len(names)} blueprint(s) checked, "
                f"{len(error_details)} error(s), {len(warning_details)} warning(s): "
                f"{_first_with_more(error_details)}"
            )
            return CheckResult(
                name="Blueprints",
                status="error",
                message=message,
                suggestion="Run 'config doctor --format json' for full details",
                details=error_details + warning_details,
            )

        if warning_details:
            return CheckResult(
                name="Blueprints",
                status="warning",
                message=(
                    f"{len(names)} blueprint(s) checked, {len(warning_details)} warning(s): "
                    f"{_first_with_more(warning_details)}"
                ),
                suggestion=(
                    "Run 'config doctor --format json' for full details"
                    if len(warning_details) > 1
                    else ""
                ),
                details=warning_details,
            )

        return CheckResult(
            name="Blueprints",
            status="ok",
            message=f"{len(names)} blueprint(s) checked, all clean",
        )
    except Exception as e:
        return CheckResult(
            name="Blueprints",
            status="error",
            message=f"Blueprint validation failed: {e}",
            suggestion="Check blueprint directory structure",
        )


@click.command("doctor")
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["text", "json"]),
    default="text",
    help="Output format (default: text)",
)
@click.option(
    "--deep",
    is_flag=True,
    default=False,
    help="Include per-environment resource counts in consistency check",
)
@click.pass_context
def doctor(ctx: click.Context, output_format: str, deep: bool) -> None:
    """Check configuration repository health.

    Runs seven checks against the configuration repository:

    \b
    1. Config repo exists with envs/ directory
    2. Environments are defined
    3. State backend is initialized
    4. SOPS/age keys are configured
    5. State/filesystem consistency
    6. Blueprint template validation
    7. Blueprint requirements installed, per environment

    Use --deep to include per-environment resource counts.

    Examples:

        # Run all config checks
        config doctor

        # JSON output for scripting
        config doctor --format json

        # Include resource counts
        config doctor --deep
    """
    try:
        config_dir = ctx.obj.get("config_dir")

        results: list[CheckResult] = []

        if output_format == "text":
            cli_console.header("Config Doctor")
            cli_console.info("")

        results.append(_check_config_repo(config_dir))
        results.append(_check_environments(config_dir))
        results.append(_check_state_backend())
        env_file_check = _check_config_env(ctx.obj.get("config_env"))
        if env_file_check is not None:
            results.append(env_file_check)
        results.append(_check_sops_keys(ctx.obj.get("age_key_default")))
        results.append(_check_consistency(config_dir, deep))
        results.append(_check_blueprints())
        results.extend(_check_requirements(config_dir))
        results.extend(_check_deprecated_secret_uris(config_dir))
        results.extend(_check_deprecated_notifications(config_dir))

        if output_format == "json":
            render_check_results_json(results)
        else:
            render_check_results_text(results, title="Config Health Check Results")

        errors = sum(1 for r in results if r.status == "error")
        if errors > 0:
            ctx.exit(1)

    except click.exceptions.Exit:
        raise
    except InfraFoundryError as exc:
        raise_cli_error("Config doctor failed", exc)
    except Exception as exc:
        raise_cli_error("Config doctor failed", exc)
